"""N04 /mcp trace middleware: bounded body peek, faithful replay, no secrets."""

import json
import logging

import httpx
import pytest
from starlette.responses import JSONResponse

from ddagent.gateway.mcp_trace import PEEK_LIMIT, MCPTrace, rpc_summary

pytestmark = pytest.mark.anyio
TOKEN = "trace-secret-token-" + "z" * 40
SESSION = "s-tracesession-value-0123456789"


def echo_app():
    seen = {}

    async def app(scope, receive, send):
        chunks, more = [], True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        seen["body"] = b"".join(chunks)
        status = 401 if scope["path"] == "/mcp" and b"deny" in seen["body"] else 200
        await JSONResponse({"length": len(seen["body"])}, status_code=status,
                           headers={"Mcp-Session-Id": "issued-transport-id"})(scope, receive, send)
    return app, seen


def records(caplog):
    rows = []
    for record in caplog.records:
        message = record.getMessage()
        if record.name == "ddagent.gateway.mcp_trace" and message.startswith("mcp_http "):
            rows.append(json.loads(message[len("mcp_http "):]))
    return rows


async def request(app, method, path="/mcp", **kwargs):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=MCPTrace(app)), base_url="http://test") as c:
        return await c.request(method, path, **kwargs)


@pytest.mark.parametrize("body,expected", [
    (b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"x":1}}', ("initialize", True)),
    (b'{"jsonrpc":"2.0","method":"notifications/initialized"}', ("notifications/initialized", False)),
    (b'{"jsonrpc":"2.0","id":3,"result":{}}', ("response", True)),
    (b'[{"jsonrpc":"2.0","id":1,"method":"tools/list"},{"method":"bad method\\n"}]', (["tools/list", "invalid"], True)),
    (b"not json", ("unparsed", False)), (b"\xff\xfe", ("unparsed", False)), (b"7", ("unparsed", False)),
    (b"[" * 2000 + b"]" * 2000, ("unparsed", False)),
])
def test_rpc_summary(body, expected):
    assert rpc_summary(body) == expected


async def test_post_is_replayed_exactly_and_summarised_without_params(caplog):
    caplog.set_level(logging.INFO, logger="ddagent.gateway.mcp_trace")
    app, seen = echo_app()
    body = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                       "params": {"name": "meta_inspect_scene", "arguments": {"session": SESSION}}}).encode()
    response = await request(app, "POST", content=body, headers={
        "Authorization": "Bearer " + TOKEN, "Mcp-Session-Id": "client-transport-id", "User-Agent": "probe/1.0\x07",
        "MCP-Protocol-Version": "2025-06-18", "Cookie": "c=" + TOKEN, "cf-ray": "abc123-EWR"})
    assert response.status_code == 200 and seen["body"] == body
    (row,) = records(caplog)
    assert row["rpc_method"] == "tools/call" and row["rpc_has_id"] is True and row["status"] == 200
    assert row["has_session_id"] is True and len(row["session_id_h8"]) == 8
    assert len(row["issued_session_id_h8"]) == 8 and row["auth_ok"] is True
    assert row["user_agent"] == "probe/1.0?" and row["cf_ray"] == "abc123-EWR"
    assert row["protocol_version"] == "2025-06-18" and row["duration_ms"] >= row["ttfb_ms"] >= 0
    text = caplog.text
    assert TOKEN not in text and SESSION not in text and "client-transport-id" not in text
    assert "meta_inspect_scene" not in text and "Authorization" not in text and "Cookie" not in text


async def test_oversize_body_is_streamed_through_unparsed(caplog):
    caplog.set_level(logging.INFO, logger="ddagent.gateway.mcp_trace")
    app, seen = echo_app()

    async def chunks():
        for _ in range(4):
            yield b"x" * (PEEK_LIMIT // 2 + 1)
    response = await request(app, "POST", content=chunks())
    assert response.status_code == 200 and response.json()["length"] == 4 * (PEEK_LIMIT // 2 + 1)
    assert records(caplog)[0]["rpc_method"] == "oversize"


async def test_rejections_and_get_are_recorded(caplog):
    caplog.set_level(logging.INFO, logger="ddagent.gateway.mcp_trace")
    app, _ = echo_app()
    assert (await request(app, "POST", content=b'{"id":1,"method":"initialize","deny":1}')).status_code == 401
    assert (await request(app, "GET", headers={"Accept": "text/event-stream"})).status_code == 200
    denied, get = records(caplog)
    assert denied["auth_ok"] is False and denied["rpc_method"] == "initialize"
    assert get["http_method"] == "GET" and get["rpc_method"] is None and get["accept"] == "text/event-stream"


async def test_other_paths_are_not_traced(caplog):
    caplog.set_level(logging.INFO, logger="ddagent.gateway.mcp_trace")
    app, _ = echo_app()
    for path in ("/healthz", "/mcpx", "/admin/sessions"):
        await request(app, "POST", path=path, content=b"{}")
    assert records(caplog) == []


async def test_body_receive_error_is_traced_and_propagated(caplog):
    caplog.set_level(logging.INFO, logger="ddagent.gateway.mcp_trace")

    async def receive():
        raise ConnectionError("synthetic disconnect")

    async def unexpected(*args):
        raise AssertionError("downstream must not run")

    with pytest.raises(ConnectionError):
        await MCPTrace(unexpected)({"type": "http", "path": "/mcp", "method": "POST", "headers": []},
                                   receive, unexpected)
    (row,) = records(caplog)
    assert row["exception"] == "ConnectionError" and row["status"] is None
    assert row["duration_ms"] >= 0


async def test_duration_stops_at_final_body_before_app_cleanup(caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="ddagent.gateway.mcp_trace")
    clock = [0.0]
    monkeypatch.setattr("ddagent.gateway.mcp_trace.time.monotonic", lambda: clock[0])

    async def app(scope, receive, send):
        clock[0] = 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        clock[0] = 2
        await send({"type": "http.response.body", "body": b"{}"})
        clock[0] = 30

    assert (await request(app, "GET")).status_code == 200
    assert records(caplog)[0]["duration_ms"] == 2000


async def test_disconnect_during_peek_is_recorded_even_if_downstream_does_not_read(caplog):
    caplog.set_level(logging.INFO, logger="ddagent.gateway.mcp_trace")

    async def receive():
        return {"type": "http.disconnect"}

    async def app(scope, receive, send):
        pass

    await MCPTrace(app)({"type": "http", "path": "/mcp", "method": "POST", "headers": []}, receive, None)
    (row,) = records(caplog)
    assert row["client_disconnected"] is True and row["rpc_method"] == "incomplete"
