"""N04: real gateway process, GET stream refusal, stateless mode and runtime-order probe."""

import hashlib
import json

import anyio
import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ddagent.agent.mcp_client import GatewayMCP
from ddagent.config import load_gateway
from ddagent.contracts.loader import load_contracts
from ddagent.gateway.schema_profiles import exposed_names
from ddagent.ops.probe_runtime import probe_runtime

pytestmark = pytest.mark.anyio
STATELESS = {"mcp": {"transport": {"stateless": True, "session_idle_timeout_s": None}}}
GET_STREAM = {"mcp": {"transport": {"get_stream": True}}}
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "n04-test", "version": "0"}}}
ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def expected(gateway):
    config = load_gateway(gateway.config)
    return sorted(exposed_names(config, load_contracts(config.contracts)))


def trace(gateway) -> list[dict]:
    rows = []
    for path in (gateway.root / "logs").glob("gateway.log*"):
        for line in path.read_text(encoding="utf-8").splitlines():
            message = json.loads(line).get("message", "")
            if message.startswith("mcp_http "):
                rows.append(json.loads(message[len("mcp_http "):]))
    return rows


async def create_session(gateway, run):
    async with httpx.AsyncClient(base_url=gateway.url, headers=gateway.admin, trust_env=False) as admin:
        created = await admin.post("/admin/sessions", json={"run_id": run, "task_id": "synthetic_0_task0",
                                                           "group": "G2"})
        assert created.status_code == 201, created.text
        return created.json()["session"]


@pytest.mark.parametrize("gateway_process", [
    {"product": True, "mcp": {"expose_tools": ["task_open", "seg_building_damage", "ras_vectorize",
                                                "ras_area", "task_submit_answer"]}},
    {"demo": True, "mcp": {"expose_tools": ["task_open", "seg_building_damage", "ras_vectorize",
                                             "ras_area", "task_submit_answer"]}},
], indirect=True)
async def test_workflow_discovery_changes_only_optional_area_classes_and_vector_scale(gateway_process):
    g = gateway_process
    product = load_gateway(g.config).product is not None
    async with httpx.AsyncClient(base_url=g.url, headers={**g.agent, **ACCEPT}, trust_env=False) as http:
        init = await http.post("/mcp", json=INIT)
        init.raise_for_status()
        http.headers["Mcp-Session-Id"] = init.headers["Mcp-Session-Id"]
        http.headers["MCP-Protocol-Version"] = INIT["params"]["protocolVersion"]

        async def listing(view=None):
            headers = {} if view is None else {"X-DDA-Tool-View": view}
            # A fixed JSON-RPC id makes the complete response body byte-comparable.
            reply = await http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            reply.raise_for_status()
            return reply.content

        original = await listing()
        # Raw default responses from the product and demo gateways at f882496.
        baseline = ("b15ad8f716acb2b0096d8c10aababb55c86522e80cae23be1bc8fc60e77e1c39" if product else
                    "e9fd3e4b99199da279786e1d9337164cff96d55f71627c3f0e90cbff37f1f519")
        assert hashlib.sha256(original).hexdigest() == baseline
        expected_body = json.loads(original)
        schemas = {t["name"]: t["inputSchema"] for t in expected_body["result"]["tools"]}
        for alias, field, concrete in [
            ("ras_area", "classes", {"type": "array", "items": {"type": "integer"}}),
            ("ras_vectorize", "pixel_size_m", {"type": "number"}),
        ]:
            schema = schemas[alias]
            assert field not in schema["required"]
            assert "anyOf" in schema["properties"][field]
            if product:
                schema["properties"][field] = concrete
        expected_bytes = json.dumps(expected_body, ensure_ascii=False, separators=(",", ":")).encode()
        assert await listing("workflow-vector-number") == expected_bytes
        assert await listing("unrecognized") == original
        assert await listing() == original


@pytest.mark.parametrize("gateway_process,allow", [({}, "POST, DELETE"), (STATELESS, "POST")],
                         indirect=["gateway_process"])
async def test_get_is_refused_after_auth_and_post_still_works(gateway_process, allow):
    g = gateway_process
    async with httpx.AsyncClient(base_url=g.url, trust_env=False, timeout=10) as http:
        assert (await http.get("/mcp", headers={"Accept": "text/event-stream"})).status_code == 401
        refused = await http.get("/mcp", headers={**g.agent, "Accept": "text/event-stream"})
        assert refused.status_code == 405 and refused.headers["allow"] == allow
        assert refused.json()["error"]["message"].startswith("Method Not Allowed")
        init = await http.post("/mcp", headers={**g.agent, **ACCEPT}, json=INIT)
        assert init.status_code == 200 and init.headers["content-type"].startswith("application/json")
        session_id = init.headers.get("mcp-session-id")
        assert (session_id is None) == (allow == "POST")
        headers = {**g.agent, **ACCEPT, "MCP-Protocol-Version": "2025-06-18",
                   **({"Mcp-Session-Id": session_id} if session_id else {})}
        listed = await http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert sorted(t["name"] for t in listed.json()["result"]["tools"]) == expected(g)
        deleted = await http.delete("/mcp", headers=headers)
        assert deleted.status_code == (405 if allow == "POST" else 200)


@pytest.mark.parametrize("gateway_process", [{}, STATELESS], indirect=True)
async def test_runtime_order_probe_passes_with_a_single_connection(gateway_process, tmp_path):
    g = gateway_process
    report = await probe_runtime(g.url + "/mcp", public_base_url=None, token=g.env["DDA_AGENT_TOKEN"],
                                 expected_tools=expected(g), output=tmp_path / "probe.json", pool=1,
                                 list_timeout_s=5, max_total_s=10)
    assert report["ok"], report
    steps = {row["step"]: row for row in report["steps"]}
    assert steps["GET"]["status"] == 405 and steps["GET"]["held_open"] is False
    assert steps["tools/list"]["status"] == 200
    assert all(0 <= row["duration_ms"] <= report["total_ms"] for row in report["steps"])
    assert g.env["DDA_AGENT_TOKEN"] not in (tmp_path / "probe.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("gateway_process", [GET_STREAM], indirect=True)
async def test_held_get_stream_reproduces_the_n03_stall(gateway_process):
    g = gateway_process
    report = await probe_runtime(g.url + "/mcp", public_base_url=None, token=g.env["DDA_AGENT_TOKEN"],
                                 expected_tools=expected(g), pool=1, list_timeout_s=2, max_total_s=10,
                                 expect_get_status=None)
    steps = {row["step"]: row for row in report["steps"]}
    assert steps["GET"]["status"] == 200 and steps["GET"]["held_open"] is True
    assert steps["tools/list"]["error"] == "PoolTimeout" and report["ok"] is False
    # Same signature as N03: initialize, initialized and GET reached the server, tools/list did not.
    # The GET row is written when the server finishes that exchange, slightly after the client closes it.
    with anyio.fail_after(10):
        while not any(row["http_method"] == "GET" for row in trace(g)):
            await anyio.sleep(.05)
    methods = [(row["http_method"], row["rpc_method"]) for row in trace(g) if row["auth_ok"]]
    assert ("POST", "initialize") in methods and ("GET", None) in methods
    assert ("POST", "tools/list") not in methods


@pytest.mark.parametrize("gateway_process", [
    {"mcp": {"expose_tools": ["meta_inspect_scene"]}},
    {"mcp": {"expose_tools": ["meta_inspect_scene"], **STATELESS["mcp"]}},
], indirect=True)
async def test_official_sdk_clients_and_trace(gateway_process):
    g = gateway_process
    session = await create_session(g, "n04-transport")
    async with httpx.AsyncClient(headers=g.agent, trust_env=False, timeout=30) as http:
        async with streamable_http_client(g.url + "/mcp", http_client=http) as (rx, tx, get_id):
            async with ClientSession(rx, tx) as client:
                await client.initialize()
                stateless = g.config.read_text(encoding="utf-8").count("stateless: true") == 1
                assert (get_id() is None) == stateless
                assert sorted(t.name for t in (await client.list_tools()).tools) == expected(g)
                result = await client.call_tool("meta_inspect_scene", {"session": session})
                assert not result.isError and json.loads(result.content[0].text)["status"] == "ok"
    async with GatewayMCP(g.url + "/mcp", g.env["DDA_AGENT_TOKEN"], timeout_s=30) as gw:
        assert len(await gw.list_tools()) == len(expected(g))
        hidden, _ = await gw.call("ledger_list_artifacts", {"session": session})
        assert hidden["status"] == "rejected" and hidden["error"]["code"] == "E-01"
    async with httpx.AsyncClient(base_url=g.url, trust_env=False) as http:
        assert (await http.post("/mcp", headers=ACCEPT, json=INIT)).status_code == 401
        assert (await http.get("/mcp", headers={**g.agent, "Accept": "text/event-stream"})).status_code == 405
    wanted = {("POST", "initialize", 200), ("POST", "notifications/initialized", 202),
              ("POST", "tools/list", 200), ("POST", "tools/call", 200), ("GET", None, 405)}
    # A row is written after its response is sent; wait for the server to log the last ones.
    with anyio.fail_after(10):
        while True:
            rows = trace(g)
            methods = {(row["http_method"], row["rpc_method"], row["status"]) for row in rows}
            if wanted <= methods and any(row["auth_ok"] is False for row in rows):
                break
            await anyio.sleep(.05)
    assert any(row["auth_ok"] is False and row["rpc_method"] == "initialize" for row in rows)
    text = "\n".join(json.dumps(row) for row in rows)
    assert session not in text and g.env["DDA_AGENT_TOKEN"] not in text and "Bearer" not in text
