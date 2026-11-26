"""OpenAI 2.31.0 client with explicit, deadline-aware retry accounting."""

import math
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import anyio
import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI

from ddagent.config import LLMConfig


@dataclass
class ToolCall:
    id: str
    name: str
    arguments_json: str


@dataclass
class LLMResponse:
    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] | None = None
    latency_s: float = 0.
    raw_finish_reason: str | None = None
    attempts: int = 1
    errors: list[str] = field(default_factory=list)
    reasoning_content: str | None = None


class LLMError(RuntimeError):
    """Safe diagnostic, without response bodies, headers or endpoint secrets."""

    def __init__(self, code: str, *, latency_s: float = 0., attempts: int = 0,
                 errors: list[str] | None = None):
        super().__init__(code)
        self.code, self.latency_s, self.attempts = code, latency_s, attempts
        self.errors = errors or []


class LLMRetryExhausted(LLMError):
    """Transient infrastructure errors persisted through the retry budget."""


class LLMDeadline(LLMError):
    """Insufficient session time for another full request."""


def validate_config(cfg: LLMConfig) -> None:
    if (not 0 <= cfg.max_retries <= 3 or not 1 <= cfg.max_llm_turns <= 25
            or not 0 < cfg.request_timeout_s <= 120 or len(cfg.retry_backoff_s) < cfg.max_retries
            or any(not math.isfinite(delay) or delay < 0 for delay in cfg.retry_backoff_s)
            or not 0 <= cfg.max_retry_after_s <= 30
            or any(not math.isfinite(price) or price < 0 for price in
                   (cfg.pricing.prompt_per_1k_tokens, cfg.pricing.completion_per_1k_tokens))):
        raise ValueError("LLM configuration exceeds protocol budgets")


class LLMClient:
    def __init__(self, cfg: LLMConfig) -> None:
        validate_config(cfg)
        self.cfg = cfg
        key = os.environ.get(cfg.api_key_env)
        if not key:
            raise ValueError("LLM API key environment variable is missing")
        # Signatures verified against installed openai 2.31.0.
        self.client = AsyncOpenAI(api_key=key, base_url=cfg.base_url,
                                 max_retries=0, timeout=cfg.request_timeout_s,
                                 http_client=httpx.AsyncClient(trust_env=False))
        self._sleep = anyio.sleep

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.aclose()

    async def aclose(self) -> None:
        await self.client.close()

    def _delay(self, exc: Exception, retry: int) -> float:
        delay = self.cfg.retry_backoff_s[retry]
        if isinstance(exc, APIStatusError) and exc.status_code == 429:
            value = exc.response.headers.get("Retry-After")
            if value:
                try:
                    wait = float(value)
                except ValueError:
                    try:
                        wait = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
                    except (ValueError, TypeError, OverflowError):
                        wait = 0.
                delay = min(self.cfg.max_retry_after_s, max(delay, wait, 0.))
        return delay

    async def complete(self, messages: list[dict], tools: list[dict], *,
                       deadline: float | None = None) -> LLMResponse:
        started = time.monotonic()
        errors: list[str] = []
        attempts = 0
        parameters = dict(model=self.cfg.model, temperature=self.cfg.temperature,
                          max_tokens=self.cfg.max_tokens, extra_body=self.cfg.extra_body)
        if tools:
            parameters.update(tools=tools, tool_choice="auto")
        if tools and self.cfg.send_parallel_tool_calls:
            parameters["parallel_tool_calls"] = False
        for retry in range(self.cfg.max_retries + 1):
            if deadline is not None and deadline - time.monotonic() < self.cfg.request_timeout_s:
                raise LLMDeadline("deadline", latency_s=time.monotonic() - started,
                                  attempts=attempts, errors=errors)
            attempts += 1
            try:
                with anyio.fail_after(self.cfg.request_timeout_s):
                    response = await self.client.chat.completions.create(messages=messages, **parameters)
                choice = response.choices[0]
                # DeepSeek's OpenAI-compatible thinking API returns this SDK
                # extra field. Preserve its exact text for subsequent tool turns.
                reasoning = getattr(choice.message, "reasoning_content", None)
                if reasoning is not None and not isinstance(reasoning, str):
                    raise LLMError("invalid_reasoning_content", latency_s=time.monotonic() - started,
                                   attempts=attempts, errors=errors + ["invalid_reasoning_content"])
                return LLMResponse(content=choice.message.content,
                    tool_calls=[ToolCall(call.id, call.function.name, call.function.arguments)
                                for call in choice.message.tool_calls or []],
                    usage=response.usage.model_dump(mode="json") if response.usage else None,
                    latency_s=time.monotonic() - started, raw_finish_reason=choice.finish_reason,
                    attempts=attempts, errors=errors, reasoning_content=reasoning)
            except (APIConnectionError, APIStatusError, TimeoutError) as exc:
                code = f"http_{exc.status_code}" if isinstance(exc, APIStatusError) else (
                    "timeout" if isinstance(exc, (TimeoutError, APITimeoutError)) else "connection")
                errors.append(code)
                transient = not isinstance(exc, APIStatusError) or exc.status_code == 429 or 500 <= exc.status_code <= 599
                if not transient or retry == self.cfg.max_retries:
                    error = LLMRetryExhausted if transient else LLMError
                    raise error(code, latency_s=time.monotonic() - started,
                                attempts=attempts, errors=errors) from None
                delay = self._delay(exc, retry)
                if deadline is not None and deadline - time.monotonic() < delay + self.cfg.request_timeout_s:
                    raise LLMDeadline("deadline", latency_s=time.monotonic() - started,
                                      attempts=attempts, errors=errors) from None
                await self._sleep(delay)
        raise AssertionError("unreachable retry state")
