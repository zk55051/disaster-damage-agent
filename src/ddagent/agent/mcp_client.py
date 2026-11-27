"""Installed MCP Streamable HTTP and private admin API clients."""

import json
import re
from contextlib import AsyncExitStack
from datetime import timedelta

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ddagent.agent.dora_compat import to_model_tool_name
from ddagent.ids import SESSION_PATTERN
from ddagent.schemas.session import Session


def _validate_session(session: str) -> None:
    if not isinstance(session, str) or not re.fullmatch(SESSION_PATTERN, session):
        raise ValueError("invalid session token")


class AdminError(RuntimeError):
    def __init__(self, status_code: int):
        super().__init__(f"admin_http_{status_code}")
        self.status_code = status_code


class AdminClient:
    def __init__(self, base_url: str, admin_token: str, *, transport=None):
        self.http = httpx.AsyncClient(base_url=base_url.rstrip("/"),
            headers={"Authorization": "Bearer " + admin_token}, timeout=30,
            trust_env=False, follow_redirects=False, transport=transport)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.http.aclose()

    async def _request(self, method: str, path: str, payload=None) -> dict:
        response = await self.http.request(method, path, json=payload)
        if response.is_error:
            raise AdminError(response.status_code)
        return response.json()

    async def new_session(self, *, run_id: str, task_id: str, group: str, split: str = "dev",
                          client: str = "local_runner", attempt_id: str | None = None,
                          preregistration: str | None = None, preregistration_sha256: str | None = None) -> dict:
        payload = dict(run_id=run_id, task_id=task_id, group=group, split=split, client=client, attempt_id=attempt_id)
        if preregistration is not None:
            payload["preregistration"] = preregistration
        if preregistration_sha256 is not None:
            payload["preregistration_sha256"] = preregistration_sha256
        return await self._request("POST", "/admin/sessions", payload)

    async def get_session(self, session: str) -> dict:
        # Strict token parsing prevents a caller from adding a path/query.
        _validate_session(session)
        return await self._request("GET", f"/admin/sessions/{session}")

    async def fallback_submit(self, session: str, *, answer: dict | None = None, raw_text: str = "",
                              evidence: dict | None = None, strategy: str | None = None,
                              source_call_id: str | None = None) -> dict:
        if strategy is None:
            payload = dict(answer=answer, raw_text=raw_text, evidence=evidence)
        else:
            # The protected server derives the entire normalized/redacted
            # source object. Runner JSON is not a second source of truth.
            payload = {"strategy": strategy}
            if answer is not None:
                payload["answer"] = answer
            if evidence is not None:
                payload["evidence"] = evidence
            if raw_text:
                payload["raw_text"] = raw_text
        if source_call_id is not None:
            payload["source_call_id"] = source_call_id
        return await self._session_post(session, "fallback_submit", payload)

    async def llm_usage(self, session: str, usage: dict) -> dict:
        return await self._session_post(session, "llm_usage", usage)

    async def close(self, session: str, reason: str = "done", detail: str = "") -> dict:
        return await self._session_post(session, "close", dict(reason=reason, detail=detail))

    async def _session_post(self, session: str, action: str, payload: dict) -> dict:
        _validate_session(session)
        return await self._request("POST", f"/admin/sessions/{session}/{action}", payload)

    async def index(self, run_id: str) -> dict:
        from ddagent.ids import validate_run_id
        validate_run_id(run_id)
        return await self._request("GET", f"/admin/runs/{run_id}/index")

    async def confirmed_session(self, token: str) -> Session:
        return Session.model_validate(await self.get_session(token))


class GatewayMCP:
    def __init__(self, url: str, token: str, *, timeout_s: float = 300):
        self.url, self.token, self.timeout_s = url, token, timeout_s
        self._names: dict[str, str] = {}

    async def __aenter__(self):
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()
        try:
            http = await self._stack.enter_async_context(httpx.AsyncClient(
                headers={"Authorization": "Bearer " + self.token}, timeout=self.timeout_s,
                follow_redirects=False, trust_env=False))
            rx, tx, _ = await self._stack.enter_async_context(
                streamable_http_client(self.url, http_client=http))
            self.session = await self._stack.enter_async_context(ClientSession(
                rx, tx, read_timeout_seconds=timedelta(seconds=self.timeout_s)))
            await self.session.initialize()
            return self
        except BaseException:
            await self._stack.aclose()
            raise

    async def __aexit__(self, *args):
        await self._stack.aclose()

    async def list_tools(self) -> list[dict]:
        tools, cursor = [], None
        while True:
            result = await self.session.list_tools(cursor=cursor)
            for tool in result.tools:
                alias = to_model_tool_name(tool.name)
                if alias in self._names and self._names[alias] != tool.name:
                    raise ValueError("MCP tool alias collision")
                self._names[alias] = tool.name
                tools.append({"type": "function", "function": {
                    "name": alias, "description": tool.description or "", "parameters": tool.inputSchema}})
            cursor = result.nextCursor
            if not cursor:
                return tools

    async def call(self, name: str, args: dict) -> tuple[dict, str]:
        result = await self.session.call_tool(self._names.get(name, name), args)
        text = "\n".join(part.text for part in result.content if part.type == "text")
        if result.isError:
            raise RuntimeError("MCP protocol call failed")
        observation = result.structuredContent
        if observation is not None:
            # Q-007: only the single string result containing a JSON object.
            if set(observation) == {"result"} and isinstance(observation["result"], str):
                try:
                    parsed = json.loads(observation["result"])
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    observation = parsed
        else:
            observation = json.loads(text)
        if not isinstance(observation, dict):
            raise ValueError("MCP observation must be an object")
        return observation, text
