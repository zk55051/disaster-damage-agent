"""Offline scripted LLM; callables see the latest observation and full history."""

import copy
import inspect
import json
import time
from collections.abc import Callable, Iterable

from ddagent.agent.llm import LLMDeadline, LLMResponse, ToolCall


class ScriptedLLM:
    def __init__(self, steps: Iterable[LLMResponse | str | Callable]):
        self.steps = iter(steps)
        self.requests: list[dict] = []

    async def complete(self, messages: list[dict], tools: list[dict], *,
                       deadline: float | None = None) -> LLMResponse:
        if deadline is not None and time.monotonic() >= deadline:
            raise LLMDeadline("deadline")
        self.requests.append(copy.deepcopy({"messages": messages, "tools": tools}))
        step = next(self.steps, "")
        if callable(step):
            previous = next((json.loads(m["content"]) for m in reversed(messages) if m["role"] == "tool"), None)
            step = step(previous, copy.deepcopy(messages))
            if inspect.isawaitable(step):
                step = await step
        if isinstance(step, str):
            return LLMResponse(content=step)
        if not isinstance(step, LLMResponse):
            raise TypeError("script step must return text or LLMResponse")
        return step

    @staticmethod
    def tool(name: str, args: dict, *, call_id: str = "script-call") -> LLMResponse:
        return LLMResponse(tool_calls=[ToolCall(call_id, name, json.dumps(args, ensure_ascii=False))])
