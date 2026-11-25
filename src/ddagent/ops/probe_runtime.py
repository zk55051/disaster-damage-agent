"""N04 platform-order MCP probe with a bounded client connection pool.

Replays the order the AgentArts runtime used on 2026-11-25 (initialize →
notifications/initialized → GET → tools/list) with raw httpx, holding a 200 GET
stream open as that runtime did. With ``pool=1`` a server that offers a
standalone SSE stream reproduces the observed stall (tools/list never reaches
the server); a server answering GET with 405 must pass. Credentials come only
from the caller (an environment variable in the CLI) and are never written.
"""

import json
import math
import ssl
import time
from contextlib import AsyncExitStack
from urllib.parse import urlsplit

import httpx

from ddagent.ledger import store as disk
from ddagent.ops.check_public import origin
from ddagent.timeutil import utc_now_iso

PROTOCOL = "2025-06-18"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def endpoint(url: str, public_base_url: str | None) -> str:
    parsed = urlsplit(url)
    if (not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.query
            or parsed.fragment or "\\" in url or any(ord(c) < 33 for c in url) or parsed.path != "/mcp"):
        raise ValueError("probe requires a credential-free .../mcp endpoint without query")
    if parsed.scheme == "http" and parsed.hostname in LOOPBACK:
        return url
    if parsed.scheme == "https":
        try:
            expected = origin(public_base_url or "")
        except ValueError:
            expected = None
        if expected is not None and origin(f"https://{parsed.netloc}") == expected:
            return url
    raise ValueError("probe URL must be loopback HTTP or the configured public HTTPS origin")


def _payload(response: httpx.Response) -> dict:
    kind = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    try:
        if kind == "application/json":
            value = response.json()
            return value if isinstance(value, dict) else {}
        if kind == "text/event-stream":
            for line in response.text.splitlines():
                if line.startswith("data:"):
                    value = json.loads(line[5:].strip() or "null")
                    if isinstance(value, dict) and "id" in value:
                        return value
    except ValueError:
        pass
    return {}


async def probe_runtime(url: str, *, public_base_url: str | None, token: str, expected_tools: list[str],
                        output=None, pool: int = 1, get_wait_s: float = 10, list_timeout_s: float = 15,
                        max_total_s: float = 10, expect_get_status: int | None = 405, transport=None) -> dict:
    target = endpoint(url, public_base_url)
    if not isinstance(pool, int) or isinstance(pool, bool) or not 1 <= pool <= 16:
        raise ValueError("pool must be an integer from 1 to 16")
    if not all(math.isfinite(v) and v > 0 for v in (get_wait_s, list_timeout_s, max_total_s)):
        raise ValueError("timeouts must be positive")
    if len(token.encode()) < 32 or not expected_tools or len(expected_tools) != len(set(expected_tools)):
        raise ValueError("missing agent token or expected tool list")
    result = {"at": utc_now_iso(), "ok": False, "url": target, "pool": pool, "protocol_version": PROTOCOL,
              "expect_get_status": expect_get_status, "steps": [], "criteria": {}}
    started = time.monotonic()

    def elapsed() -> float:
        return round((time.monotonic() - started) * 1000, 1)

    def step(name: str, **fields) -> None:
        result["steps"].append({"step": name, "t_ms": elapsed(),
                                "duration_ms": round((time.monotonic() - operation_started) * 1000, 1), **fields})

    headers = {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream",
               "Content-Type": "application/json"}
    options = {"limits": httpx.Limits(max_connections=pool, max_keepalive_connections=pool),
               "timeout": httpx.Timeout(list_timeout_s), "trust_env": False, "follow_redirects": False}
    if transport is not None:
        options["transport"] = transport
    elif target.startswith("https://"):
        options["verify"] = ssl.create_default_context()
    get_status, list_status, tools, session_id = None, None, None, None
    async with httpx.AsyncClient(**options) as http:
        try:
            async with AsyncExitStack() as streams:
                operation_started = time.monotonic()
                response = await http.post(target, headers=headers, json={
                    "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                        "protocolVersion": PROTOCOL, "capabilities": {},
                        "clientInfo": {"name": "ddagent-probe-runtime", "version": "1.0"}}})
                body = _payload(response)
                session_id = response.headers.get("mcp-session-id")
                negotiated = body.get("result", {}).get("protocolVersion") if isinstance(body.get("result"), dict) else None
                step("initialize", status=response.status_code, session_id=session_id is not None,
                     result=isinstance(body.get("result"), dict))
                if response.status_code != 200 or not isinstance(body.get("result"), dict):
                    raise LookupError("initialize failed")
                headers["MCP-Protocol-Version"] = negotiated if isinstance(negotiated, str) else PROTOCOL
                if session_id:
                    headers["Mcp-Session-Id"] = session_id
                operation_started = time.monotonic()
                response = await http.post(target, headers=headers,
                                           json={"jsonrpc": "2.0", "method": "notifications/initialized"})
                step("notifications/initialized", status=response.status_code)
                try:
                    operation_started = time.monotonic()
                    get = await streams.enter_async_context(http.stream(
                        "GET", target, headers={**headers, "Accept": "text/event-stream"},
                        timeout=httpx.Timeout(get_wait_s)))
                    get_status = get.status_code
                    held = get_status == 200
                    if not held:
                        await get.aclose()  # release the pooled connection
                    step("GET", status=get_status, held_open=held, allow=get.headers.get("allow"))
                except httpx.TimeoutException as exc:
                    step("GET", error=type(exc).__name__)
                try:
                    operation_started = time.monotonic()
                    response = await http.post(target, headers=headers,
                                               json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
                    list_status = response.status_code
                    body = _payload(response)
                    listed = body.get("result", {}).get("tools") if isinstance(body.get("result"), dict) else None
                    if isinstance(listed, list):
                        tools = [item.get("name") for item in listed if isinstance(item, dict)]
                    step("tools/list", status=list_status, tool_count=None if tools is None else len(tools),
                         next_cursor=bool(isinstance(body.get("result"), dict) and body["result"].get("nextCursor")))
                except httpx.TimeoutException as exc:
                    # PoolTimeout here is the N03 signature: tools/list never left the client.
                    step("tools/list", error=type(exc).__name__)
        except LookupError:
            pass
        except httpx.HTTPError as exc:
            step("transport_error", error=type(exc).__name__)
        if session_id:
            try:
                operation_started = time.monotonic()
                response = await http.delete(target, headers=headers, timeout=httpx.Timeout(min(list_timeout_s, 10)))
                step("DELETE", status=response.status_code)
            except httpx.HTTPError as exc:
                step("DELETE", error=type(exc).__name__)
    total = elapsed()
    expected = sorted(expected_tools)
    criteria = result["criteria"]
    criteria["get"] = (expect_get_status is None) or get_status == expect_get_status
    criteria["tools_list"] = (list_status == 200 and tools is not None and len(tools) == len(set(tools))
                              and sorted(tools) == expected)
    criteria["total_within_limit"] = total <= max_total_s * 1000
    result.update(total_ms=total, tools=tools, missing=sorted(set(expected) - set(tools or [])),
                  unexpected_count=len(set(tools or []) - set(expected)), ok=all(criteria.values()))
    from ddagent.ops.redact import redact

    def clean(value):
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if isinstance(value, list):
            return [clean(item) for item in value]
        return redact(value, secrets=(token,)) if isinstance(value, str) else value

    result = clean(result)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        disk.write_json(output, result)
    return result
