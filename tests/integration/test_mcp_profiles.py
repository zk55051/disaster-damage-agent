"""Real MCP text parity and unchanged P1 behind compatibility schemas."""

import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from ddagent.config import MCPConfig, load_gateway, load_paths
from ddagent.contracts.loader import load_contracts
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.gateway.executor import Executor
from ddagent.gateway.mcp_server import build_server
from ddagent.gateway.sessions import NewSession, SessionStore
from ddagent.ops.schema_lint import lint_tool
from tests.helpers.chart_v2 import setup
from tests.helpers.gateway_synthetic import setup as synthetic_setup

pytestmark = pytest.mark.anyio


async def invoke(executor, name, arguments):
    server, _ = build_server(executor)
    async with create_connected_server_and_client_session(server) as client:
        response = await client.call_tool(name, arguments)
        assert response.isError is False and len(response.content) == 1
        return response.content[0].text


async def test_same_call_observation_is_byte_identical_across_profiles(gateway_case):
    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="mcp-parity", task_id="synthetic_0_task0", group="G2"))
    args = {"session": state.session, "pre_image_path": "@in.pre_image.image_path",
            "post_image_path": "@in.post_image.image_path"}
    await c.bridge.start()
    try:
        strict = await invoke(c.executor, "seg_building_damage", args)
        assert json.loads(strict)["status"] == "ok"
        c.config.mcp = MCPConfig(schema_profile="compat")
        compat = await invoke(c.executor, "seg_building_damage", args)
        assert strict.encode("utf-8") == compat.encode("utf-8")
        assert c.store.calls[state.session][-1].status == "REPLAYED"
    finally:
        await c.bridge.stop()


async def test_fresh_execution_and_rejection_are_byte_identical(tmp_path, monkeypatch):
    monkeypatch.setattr("ddagent.gateway.sessions.new_session_token", lambda: "s-" + "7" * 16)
    observations = []
    for profile in ("strict", "compat"):
        config = load_gateway(synthetic_setup(tmp_path / profile, 0))
        config.mcp = MCPConfig(schema_profile=profile)
        paths, contracts = load_paths(config.paths_config), load_contracts(config.contracts)
        paths.runs_root.mkdir()
        store = SessionStore(config, paths)
        bridge = FakeBridge(paths.bridge_tmp)
        executor = Executor(config, contracts, store, bridge)
        state, _ = await store.create(NewSession(run_id="fresh-parity", task_id="synthetic_0_task0", group="G2"))
        await bridge.start()
        try:
            sequence = []
            for name, args in [
                ("seg_building_damage", {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}),
                ("ras_area", {"mask_path": "@s0.mask_path", "pixel_size_m": .8, "classes": [3]}),
                ("ras_area", {"mask_path": "@s0.mask_path", "pixel_size_m": True})]:
                sequence.append(await invoke(executor, name, {"session": state.session, **args}))
            assert all(row.status != "REPLAYED" for row in store.calls[state.session])
            assert json.loads(sequence[-1])["error"]["code"] == "E-01"
            observations.append(sequence)
        finally:
            await bridge.stop()
    assert [text.encode("utf-8") for text in observations[0]] == [text.encode("utf-8") for text in observations[1]]


async def test_compat_json_text_field_pattern_and_strict_p1(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="mcp-json", task_id="synthetic_0_task0", group="G2"))
    args = {"session": state.session, "values": [{"v": 7}], "value_field": "v"}
    await c.bridge.start()
    try:
        strict = await invoke(c.executor, "tool_chart_data", args)
        c.config.mcp = MCPConfig(schema_profile="compat")
        compat = await invoke(c.executor, "tool_chart_data", {**args, "values": json.dumps(args["values"])})
        assert strict == compat and json.loads(compat)["status"] == "ok"
        failed = json.loads(await invoke(c.executor, "tool_chart_data", {**args, "value_field": "../private"}))
        assert failed["status"] == "rejected" and failed["error"]["code"] == "E-01"
        assert not c.store.calls[state.session][-1].executed
        server, _ = build_server(c.executor)
        async with create_connected_server_and_client_session(server) as client:
            for tool in (await client.list_tools()).tools:
                flags = lint_tool(tool)["flags"]
                assert not any(flags[key] for key in ("anyOf", "oneOf", "type_null", "empty_schema", "pattern"))
    finally:
        await c.bridge.stop()


async def test_hidden_tool_is_e01_and_recorded_and_cannot_open_demo(gateway_case):
    c = gateway_case
    c.config.demo.enabled = True
    c.config.demo.task_ids = ["synthetic_0_task0"]
    c.config.mcp = MCPConfig(expose_tools=["meta_inspect_scene"], schema_profile="compat")
    c.executor = Executor(c.config, c.contracts, c.store, c.bridge)
    state, _ = await c.store.create(NewSession(run_id="mcp-subset", task_id="synthetic_0_task0", group="G2"))
    server, _ = build_server(c.executor)
    async with create_connected_server_and_client_session(server) as client:
        assert [tool.name for tool in (await client.list_tools()).tools] == ["meta_inspect_scene"]
        response = await client.call_tool("calc_div", {"session": state.session, "a": 2, "b": 1})
        rejected = json.loads(response.content[0].text)
        assert not response.isError and rejected["error"]["code"] == "E-01"
        assert c.store.calls[state.session][-1].observation == rejected
        assert not c.store.calls[state.session][-1].executed
        response = await client.call_tool("task_open", {"task_id": "synthetic_0_task0"})
        assert json.loads(response.content[0].text)["error"]["code"] == "E-01"
        assert len(c.store.sessions) == 1
