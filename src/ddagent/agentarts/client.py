"""Configurable adapter, verified only against synthetic JSON/SSE services.

Signatures and event semantics checked in installed httpx 0.28.1,
httpx-sse 0.4.3 and jinja2 3.1.6. No AgentArts wire format is assumed.
"""

import json
import math
import os
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx
from httpx_sse import SSEError, aconnect_sse
from jinja2 import StrictUndefined, TemplateError
from jinja2.sandbox import SandboxedEnvironment

from ddagent.agentarts.jsonpath import get_path, parse_path
from ddagent.config import AgentArtsConfig, ConfigError, _expand

_ENV_NAME = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-[^}]*)?\}")
_SENSITIVE = re.compile(r"authorization|cookie|token|secret|password|credential|api[-_]?key|auth[-_]?key", re.I)


@dataclass
class AgentArtsResponse:
    text: str
    conversation_id: str | None
    trace_id: str | None
    http_status: int
    latency_s: float
    raw: dict[str, Any]


class AgentArtsError(RuntimeError):
    """Only safe codes and sanitized partial data; never retain a request object."""

    def __init__(self, code: str, *, http_status: int | None = None,
                 latency_s: float = 0., attempts: int = 0, raw: dict | None = None):
        super().__init__(code)
        self.code, self.http_status = code, http_status
        self.latency_s, self.attempts, self.raw = latency_s, attempts, raw or {}


class AgentArtsClient:
    def __init__(self, cfg: AgentArtsConfig, *, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg.model_copy(deep=True)
        cfg = self.cfg
        if (not math.isfinite(cfg.timeout_s) or cfg.timeout_s <= 0 or
                not 0 <= cfg.connect_retries <= 2):
            raise ConfigError("invalid AgentArts timeout/retry budget")
        self._secret_names = {name for name in os.environ if _SENSITIVE.search(name)}
        self._secret_names.update(name for value in cfg.headers.values() for name in _ENV_NAME.findall(value))
        self._secret_names.update(name for names in cfg._header_envs.values() for name in names)
        self._sensitive_headers = {key.lower() for key, value in cfg.headers.items()
                                   if _SENSITIVE.search(key) or _ENV_NAME.search(value)}
        self._sensitive_headers.update(key.lower() for key, names in cfg._header_envs.items() if names)
        self._known_secrets: set[str] = set()
        response = cfg.response
        for path in (response.text_path, response.conversation_id_path, response.trace_id_path):
            if path:
                parse_path(path)
        if response.mode == "json" and not response.text_path:
            raise ConfigError("JSON response requires text_path")
        if response.mode == "sse":
            if response.sse.data_prefix != "data:" or not response.sse.done_marker:
                raise ConfigError("SSE requires standard data: events and an explicit done marker")
            parse_path(self._text_field())
        try:
            environment = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
            environment.globals.clear()
            environment.filters = {"tojson": environment.filters["tojson"]}
            self._template = environment.from_string(cfg.body_template)
        except TemplateError:
            raise ConfigError("invalid AgentArts body template") from None
        # No transport retries, redirects, proxy environment or cookie persistence
        # across calls: POST conversations must not be silently sent a second time.
        self._transport = transport

    def _secrets(self) -> list[str]:
        values = {os.environ[name] for name in self._secret_names if os.environ.get(name)}
        for key, value in self.cfg.headers.items():
            if key.lower() in self._sensitive_headers or _SENSITIVE.search(key):
                expanded = value if self.cfg._expanded else _expand(value)
                values.add(expanded)
                if expanded.lower().startswith("bearer "):
                    values.add(expanded[7:])
        self._known_secrets.update(filter(None, values))
        return sorted(self._known_secrets, key=len, reverse=True)

    def _clean(self, value: Any) -> Any:
        secrets = self._secrets()
        def clean(item):
            if isinstance(item, str):
                for secret in secrets:
                    item = item.replace(secret, "[redacted]")
                return item
            if isinstance(item, list):
                return [clean(v) for v in item]
            if isinstance(item, dict):
                return {clean(k): clean(v) for k, v in item.items()
                        if not _SENSITIVE.search(k) and k.lower() not in self._sensitive_headers}
            return item
        return clean(value)

    def _text_field(self) -> str:
        field = self.cfg.response.sse.text_field
        return field if field.startswith("$") else "$." + field

    def _ids(self, payload: Any, ids: dict) -> None:
        for field in ("conversation_id", "trace_id"):
            path = getattr(self.cfg.response, field + "_path")
            value = get_path(payload, path) if path else None
            if value is not None:
                if not isinstance(value, str) or (ids[field] is not None and value != ids[field]):
                    raise AgentArtsError("invalid_response_id")
                ids[field] = value

    async def send(self, message: str, conversation_id: str | None = None) -> AgentArtsResponse:
        """Send one conversation request, with at most two pre-send connect retries."""
        started = time.monotonic()
        attempts, status = 0, None
        raw = {"mode": self.cfg.response.mode, "headers": {}, "complete": False}
        ids = {"conversation_id": None, "trace_id": None}
        try:
            headers = self.cfg.headers if self.cfg._expanded else _expand(self.cfg.headers)
            endpoint = self.cfg.endpoint if self.cfg._expanded else _expand(self.cfg.endpoint)
            url = urlsplit(endpoint)
            if (url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or
                    url.fragment or any(secret in endpoint for secret in self._secrets())):
                raise ConfigError("invalid or credential-bearing AgentArts endpoint")
            payload = json.loads(self._template.render(message=message, conversation_id=conversation_id))
        except (ValueError, TypeError, TemplateError):
            raise ConfigError("invalid AgentArts request configuration/template") from None
        async def trace(event, info):
            nonlocal sending
            if ".send_request_" in event:
                sending = True
        try:
            with anyio.fail_after(self.cfg.timeout_s):
                async with httpx.AsyncClient(transport=self._transport, trust_env=False,
                        follow_redirects=False, timeout=self.cfg.timeout_s) as http:
                    for retry in range(self.cfg.connect_retries + 1):
                        attempts += 1
                        sending, received = False, False
                        try:
                            kwargs = dict(headers=dict(headers), json=payload, extensions={"trace": trace})
                            if self.cfg.response.mode == "json":
                                async with http.stream(self.cfg.method, endpoint, **kwargs) as response:
                                    received = True
                                    status = response.status_code
                                    raw["headers"] = self._clean(dict(response.headers))
                                    if not 200 <= status < 300:
                                        raise AgentArtsError("http_error")
                                    await response.aread()
                                    data = response.json()
                                    raw["body"] = self._clean(data)
                                    text = get_path(data, self.cfg.response.text_path)
                                    if not isinstance(text, str):
                                        raise AgentArtsError("missing_or_invalid_text")
                                    self._ids(data, ids)
                            else:
                                raw["events"] = []
                                chunks, saw_text, done = [], False, False
                                async with aconnect_sse(http, self.cfg.method, endpoint, **kwargs) as source:
                                    received = True
                                    status = source.response.status_code
                                    raw["headers"] = self._clean(dict(source.response.headers))
                                    if not 200 <= status < 300:
                                        raise AgentArtsError("http_error")
                                    # httpx-sse dispatches whole events (multiline data
                                    # joined with LF), using httpx's incremental UTF-8 decoder.
                                    source.response.encoding = "utf-8"
                                    async for event in source.aiter_sse():
                                        if event.data == self.cfg.response.sse.done_marker:
                                            done = True
                                            break
                                        if not event.data:  # comments/heartbeat/id-only events
                                            continue
                                        data = json.loads(event.data)
                                        raw["events"].append(self._clean(data))
                                        self._ids(data, ids)
                                        piece = get_path(data, self._text_field())
                                        if piece is not None:
                                            if not isinstance(piece, str):
                                                raise AgentArtsError("invalid_sse_text")
                                            saw_text = True
                                            chunks.append(piece)
                                if not done:
                                    raise AgentArtsError("incomplete_sse")
                                if not saw_text:
                                    raise AgentArtsError("missing_or_invalid_text")
                                text = "".join(chunks)
                            raw.update(complete=True, attempts=attempts)
                            return AgentArtsResponse(self._clean(text), self._clean(ids["conversation_id"]),
                                self._clean(ids["trace_id"]), status, time.monotonic() - started, self._clean(raw))
                        except (httpx.ConnectError, httpx.ConnectTimeout):
                            # The installed transport maps these only from connection
                            # establishment. Trace additionally forbids retries once
                            # header/body transmission started, even with a bad transport.
                            if sending or received or retry == self.cfg.connect_retries:
                                raise
        except (httpx.HTTPError, SSEError, ValueError, TimeoutError, AgentArtsError) as exc:
            code = (exc.code if isinstance(exc, AgentArtsError) else
                    "timeout" if isinstance(exc, (httpx.TimeoutException, TimeoutError)) else
                    "connection" if isinstance(exc, httpx.ConnectError) else
                    "invalid_response" if isinstance(exc, SSEError) else
                    "transport_error" if isinstance(exc, httpx.HTTPError) else "invalid_response")
            raw.update(complete=False, attempts=attempts)
            raise AgentArtsError(code, http_status=status, latency_s=time.monotonic() - started,
                                 attempts=attempts, raw=self._clean(raw)) from None
        raise AssertionError("unreachable AgentArts retry state")
