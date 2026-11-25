"""N04 per-exchange /mcp transport trace: timing, JSON-RPC method and header facts only.

One log line per HTTP exchange on /mcp (logger ``ddagent.gateway.mcp_trace``,
message ``mcp_http {json}``). It exists to diagnose platform MCP clients whose
own traces are unavailable. Never recorded: Authorization, Cookie, request
params/arguments, response bodies, query strings or the tool-level session.
The Mcp-Session-Id transport header is recorded only as a short SHA-256 prefix.
"""

import hashlib
import json
import logging
import re
import time

from starlette.datastructures import Headers

from ddagent.timeutil import utc_now_iso

logger = logging.getLogger(__name__)

PEEK_LIMIT = 64 * 1024
HEADER_LIMIT = 160
BATCH_LIMIT = 16
METHOD = re.compile(r"[A-Za-z0-9_/.$-]{1,64}")
UNPRINTABLE = re.compile(r"[\x00-\x1f\x7f]")


def _header(headers: Headers, name: str) -> str | None:
    value = headers.get(name)
    if value is None:
        return None
    return UNPRINTABLE.sub("?", value)[:HEADER_LIMIT]


def _h8(value: str | None) -> str | None:
    return hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:8] if value else None


def _one(item) -> tuple[str, bool]:
    if not isinstance(item, dict):
        return "unparsed", False
    has_id = "id" in item
    method = item.get("method")
    if isinstance(method, str):
        return (method if METHOD.fullmatch(method) else "invalid"), has_id
    if "result" in item or "error" in item:
        return "response", has_id
    return "unparsed", has_id


def rpc_summary(body: bytes) -> tuple[str | list[str], bool]:
    """JSON-RPC method name(s) and whether any message carries an id."""
    try:
        value = json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return "unparsed", False
    if isinstance(value, list):
        rows = [_one(item) for item in value[:BATCH_LIMIT]]
        return [method for method, _ in rows], any(has_id for _, has_id in rows)
    return _one(value)


class MCPTrace:
    """Pure ASGI middleware; buffers at most PEEK_LIMIT (+1 chunk) and replays it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not (path == "/mcp" or path.startswith("/mcp/")):
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        headers = Headers(scope=scope)
        session_header = headers.get("mcp-session-id")
        record = {"t_start": utc_now_iso(), "http_method": scope["method"], "status": None, "ttfb_ms": None,
                  "duration_ms": None, "rpc_method": None, "rpc_has_id": None,
                  "has_session_id": session_header is not None, "session_id_h8": _h8(session_header),
                  "issued_session_id_h8": None,
                  "protocol_version": _header(headers, "mcp-protocol-version"),
                  "accept": _header(headers, "accept"), "content_type": _header(headers, "content-type"),
                  "user_agent": _header(headers, "user-agent"), "cf_ray": _header(headers, "cf-ray"),
                  "client_disconnected": False, "auth_ok": None}
        pending: list[dict] = []

        def disconnected():
            record["client_disconnected"] = True
            if record["duration_ms"] is None:
                record["duration_ms"] = round((time.monotonic() - started) * 1000, 1)

        async def traced_receive():
            message = pending.pop(0) if pending else await receive()
            if message["type"] == "http.disconnect":
                disconnected()
            return message

        async def traced_send(message):
            if message["type"] == "http.response.start":
                record["status"] = message["status"]
                record["ttfb_ms"] = round((time.monotonic() - started) * 1000, 1)
                issued = Headers(raw=message.get("headers", [])).get("mcp-session-id")
                record["issued_session_id_h8"] = _h8(issued)
            await send(message)
            if (message["type"] == "http.response.body" and not message.get("more_body", False)
                    and record["duration_ms"] is None):
                record["duration_ms"] = round((time.monotonic() - started) * 1000, 1)

        try:
            if scope["method"] == "POST":
                size, complete = 0, False
                while True:
                    message = await receive()
                    pending.append(message)
                    if message["type"] != "http.request":
                        if message["type"] == "http.disconnect":
                            disconnected()
                        break
                    size += len(message.get("body", b""))
                    if size > PEEK_LIMIT:
                        break
                    if not message.get("more_body", False):
                        complete = True
                        break
                if size > PEEK_LIMIT:
                    record["rpc_method"] = "oversize"
                elif complete:
                    body = b"".join(m.get("body", b"") for m in pending if m["type"] == "http.request")
                    record["rpc_method"], record["rpc_has_id"] = rpc_summary(body)
                else:
                    record["rpc_method"] = "incomplete"
            await self.app(scope, traced_receive, traced_send)
        except BaseException as exc:
            record["exception"] = type(exc).__name__
            raise
        finally:
            if record["duration_ms"] is None:
                record["duration_ms"] = round((time.monotonic() - started) * 1000, 1)
            record["auth_ok"] = None if record["status"] is None else record["status"] != 401
            logger.info("mcp_http %s", json.dumps(record, ensure_ascii=False, separators=(",", ":")))
