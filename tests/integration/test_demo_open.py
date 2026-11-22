"""Demo registration and execution work without any pre-existing session."""

import json

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ddagent.gateway.executor import Executor
from ddagent.gateway.mcp_server import build_server

pytestmark = pytest.mark.anyio


async def test_disabled_and_whitelist_demo(answer_gateway):
    c = answer_gateway
    assert "task_open" not in c.executor.gateway_schemas
    disabled = await c.executor.handle_call("task_open", {"task_id": "synthetic_0_task0"})
    assert disabled["error"]["code"] == "E-01"
    c.config.demo.enabled = True
    c.config.demo.task_ids = ["synthetic_0_task0"]
    executor = Executor(c.config, c.contracts, c.store, c.bridge)
    _, manager = build_server(executor)
    assert manager is not None
    bad = await executor.handle_call("task_open", {"task_id": "synthetic_1_task0"})
    assert bad["error"]["code"] == "E-05" and not c.store.sessions
    opened = await executor.handle_call("task_open", {"task_id": "synthetic_0_task0"})
    assert opened["status"] == "ok", opened
    token = opened["result"]["session"]
    assert token in c.store.sessions and c.store.get(token).group == "DEMO"
    assert c.store.get(token).client == "agentarts_demo" and c.store.task(c.store.get(token)).split == "dev"
    assert "ANSWER_FIELDS" in opened["result"]["answer_fields_hint"] and "@in." in json.dumps(opened)
    assert c.store.calls[token][0].tool == "gateway.task_open"
    assert (await executor.handle_call("task_open", {"task_id": "synthetic_0_task0"}))["error"]["code"] == "E-11"


@pytest.mark.parametrize("gateway_process", [{"demo": True}], indirect=True)
async def test_demo_over_real_mcp_without_session(gateway_process):
    g = gateway_process
    async with httpx.AsyncClient(headers=g.agent, trust_env=False) as http:
        async with streamable_http_client(g.url + "/mcp", http_client=http) as (rx, tx, _):
            async with ClientSession(rx, tx) as client:
                await client.initialize()
                tools = {t.name: t for t in (await client.list_tools()).tools}
                assert tools["task_open"].inputSchema["required"] == ["task_id"]
                assert "session" not in tools["task_open"].inputSchema["properties"]
                result = await client.call_tool("task_open", {"task_id": "synthetic_0_task0"})
                opened = json.loads(result.content[0].text)
                assert opened["status"] == "ok" and opened["result"]["session"].startswith("s-")
