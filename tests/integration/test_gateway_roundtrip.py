"""Installed MCP client over a real loopback socket, against a fresh gateway process."""

import asyncio
import html
import json
import re

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.replay import ReplayRecord, RunIndexLine
from ddagent.schemas.session import InputRecord, Session


@pytest.mark.anyio
async def test_gateway_roundtrip(gateway_process):
    gateway = gateway_process
    async with httpx.AsyncClient(base_url=gateway.url, headers=gateway.admin, trust_env=False) as admin:
        request = {"run_id": "roundtrip", "task_id": "synthetic_0_task0", "group": "G2"}
        created = await admin.post("/admin/sessions", json=request)
        assert created.status_code == 201, created.text
        info = created.json()
        token = info["session"]
        assert info["attempt_id"] == "a1" and info["profile"] == "bind"
        assert "abs_path" not in created.text and str(gateway.root) not in created.text
        assert (await admin.post("/admin/sessions", json=request)).status_code == 409
        async with httpx.AsyncClient(headers=gateway.agent, trust_env=False) as http:
            async with streamable_http_client(gateway.url + "/mcp", http_client=http) as (rx, tx, get_id):
                async with ClientSession(rx, tx) as client:
                    await client.initialize()
                    assert get_id() is not None
                    tools = (await client.list_tools()).tools
                    assert {t.name for t in tools} == {
                        "seg_building_damage", "seg_building_damage_opt_sar", "ras_area", "ras_vectorize",
                        "vec_connected_components", "vec_intersect", "vec_buffer", "calc_div",
                        "meta_inspect_scene", "ledger_list_artifacts", "task_submit_answer"}
                    assert all("session" in t.inputSchema["required"] for t in tools)
                    assert all(t.inputSchema["additionalProperties"] is False for t in tools)

                    async def call(alias, **args):
                        response = await client.call_tool(alias, {"session": token, **args})
                        assert response.isError is False and len(response.content) == 1
                        return json.loads(response.content[0].text)

                    seg = await call("seg_building_damage", pre_image_path="@in.pre_image.image_path",
                                     post_image_path="@in.post_image.image_path")
                    assert seg["status"] == "ok" and seg["result"]["mask_path"] == "@s0.mask_path"
                    area = await call("ras_area", mask_path="@s0.mask_path", pixel_size_m=.3, classes="[3]")
                    assert area["status"] == "ok" and area["result"]["area_m2"] > 0
                    ledger = await call("ledger_list_artifacts")
                    assert ledger["result"]["artifacts"][0]["handle"] == "@s0.mask_path"
                    scene = await call("meta_inspect_scene")
                    assert len(scene["result"]["inputs"]) == 3
                    assert all(r["crs"] is not None for r in scene["result"]["inputs"])
                    bad = await call("ras_area", mask_path="C:/forbidden/input.tif", pixel_size_m=.3)
                    assert bad["error"]["code"] == "E-05" and bad["step"] == 4
                    schema = await call("ras_area", mask_path="@s0.mask_path", pixel_size_m=True)
                    assert schema["error"]["code"] == "E-01"
                    unknown = await client.call_tool("calc_div", {"session": "s-0000000000000000", "a": 1, "b": 2})
                    assert json.loads(unknown.content[0].text)["error"]["message"] == "unknown session"
                    steps = await asyncio.gather(call("calc_div", a=1, b=2), call("calc_div", a=3, b=4))
                    assert sorted(s["step"] for s in steps) == [6, 7]
                    submitted = await call("task_submit_answer", answer={"area": area["result"]["area_m2"]},
                                           evidence={"area": "@s1.area_m2"})
                    assert submitted["status"] == "ok" and submitted["result"]["verdict"] == "accepted"
                    async with httpx.AsyncClient(trust_env=False) as public:
                        page = await public.get(submitted["result"]["evidence_url"])
                        assert page.status_code == 200 and "Built with DINOv3" in page.text
                        source = html.unescape(re.search(r'<img src="([^"]+)"', page.text)[1])
                        image = await public.get(gateway.url + source)
                        assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
                    assert (await admin.post(f"/admin/sessions/{token}/fallback_submit", json={"answer": {}})).status_code == 409
                    usage = await admin.post(f"/admin/sessions/{token}/llm_usage", json={"model": "synthetic",
                        "base_url_host": "https://user:synthetic-secret@example.invalid/v1?key=synthetic",
                        "turns": 2, "prompt_tokens": 17, "completion_tokens": 9})
                    assert usage.status_code == 200 and usage.json()["base_url_host"] == "example.invalid"
                    closed = await admin.post(f"/admin/sessions/{token}/close", json={"reason": "done"})
                    assert closed.json()["state"] == "closed"
                    assert "replay_record_path" in closed.json()
                    assert (await call("calc_div", a=1, b=2))["error"]["code"] == "E-11"
                    assert (await admin.post(f"/admin/sessions/{token}/close", json={"reason": "done"})).status_code == 200
        directory = gateway.root / "runs_root/roundtrip/synthetic_0_task0/a1"
        inputs = [InputRecord.model_validate(row) for row in json.loads((directory / "inputs.json").read_text())]
        assert len(inputs) == 3 and inputs[2].file.width == 64
        calls = [ToolCallRecord.model_validate_json(row) for row in (directory / "calls.jsonl").read_text().splitlines()]
        assert len(calls) == 10 and [c.step_idx for c in calls] == list(range(10))
        assert calls[0].executed and calls[0].outputs == ["@s0.mask_path"]
        assert calls[0].idempotency_key and calls[0].metrics.runtime_s >= 0
        assert calls[0].observation == seg and not calls[0].metrics.cache_hit
        assert calls[0].raw_output["mask_path"].endswith(".tif")
        artifacts = json.loads((directory / "ledger.json").read_text())
        assert artifacts == json.loads((directory / "artifacts.json").read_text())
        assert artifacts[0]["shape"] == [64, 64] and artifacts[0]["value_set"] == [0, 1, 2, 3]
        assert calls[1].llm_raw_args["classes"] == [3]
        assert not calls[2].executed and calls[2].resolved_args is None
        assert all(str(gateway.root) not in json.dumps(c.observation) for c in calls)
        state = Session.model_validate_json((directory / "session.json").read_text())
        assert state.next_step == 10 and state.state == "closed"
        index = (gateway.root / "runs_root/roundtrip/index.jsonl").read_text().splitlines()
        assert len(index) == 1 and RunIndexLine.model_validate_json(index[0]).n_calls == 9
        assert (directory / "replay_record.json").exists()
        replay = ReplayRecord.model_validate_json((directory / "replay_record.json").read_text())
        assert replay.llm.prompt_tokens == 17 and replay.final.answer == {"area": area["result"]["area_m2"]}


@pytest.mark.anyio
async def test_gateway_scope_conflicts_and_unsigned_evidence(gateway_process):
    gateway = gateway_process
    async with httpx.AsyncClient(base_url=gateway.url, headers=gateway.admin, trust_env=False) as admin:
        base = {"run_id": "isolation", "task_id": "synthetic_0_task0", "group": "G1"}
        responses = await asyncio.gather(*[admin.post("/admin/sessions", json=base) for _ in range(2)])
        assert sorted(r.status_code for r in responses) == [201, 409]
        assert (await admin.post("/admin/sessions", json={**base, "split": "test"})).status_code == 409
        assert (await admin.post("/admin/sessions", json={**base, "task_id": "../escape_task0"})).status_code == 400
        assert (await admin.post("/admin/sessions", json={**base, "run_id": "../escape"})).status_code == 400
        assert (await admin.get("/evidence/s-0000000000000000")).status_code == 403
        assert (await admin.get("/artifacts/s-0000000000000000/anything")).status_code == 403
        assert (await admin.get("/mcp/", headers=gateway.agent)).status_code == 404
        fallback_token = (await admin.post("/admin/sessions", json={**base, "task_id": "synthetic_1_task0"})).json()["session"]
        fallback = await admin.post(f"/admin/sessions/{fallback_token}/fallback_submit", json={
            "answer": {"area": 12}, "evidence": None, "raw_text": "<Answer>synthetic</Answer>"})
        assert fallback.status_code == 200 and fallback.json()["verdict"] == "accepted_unverified"
        assert fallback.json()["shadow_events"] and not fallback.json()["events"]
        assert (await admin.post(f"/admin/sessions/{fallback_token}/close", json={"reason": "done"})).status_code == 200

@pytest.mark.anyio
@pytest.mark.parametrize("gateway_process", [{"deadline": .01}], indirect=True)
async def test_expired_session_over_real_sdk(gateway_process):
    gateway = gateway_process
    async with httpx.AsyncClient(base_url=gateway.url, headers=gateway.admin, trust_env=False) as admin:
        response = await admin.post("/admin/sessions", json={
            "run_id": "expired", "task_id": "synthetic_0_task0", "group": "G1"})
        token = response.json()["session"]
        await asyncio.sleep(.02)
        async with httpx.AsyncClient(headers=gateway.agent, trust_env=False) as http:
            async with streamable_http_client(gateway.url + "/mcp", http_client=http) as (rx, tx, _):
                async with ClientSession(rx, tx) as client:
                    await client.initialize()
                    result = await client.call_tool("calc_div", {"session": token, "a": 1, "b": 2})
                    assert not result.isError
                    observation = json.loads(result.content[0].text)
                    assert observation["error"]["code"] == "E-11" and observation["step"] == 0
        state = (await admin.get(f"/admin/sessions/{token}")).json()
        assert state["state"] == "expired" and state["next_step"] == 1


@pytest.mark.anyio
@pytest.mark.parametrize("gateway_process", [{"checkpoint": True}], indirect=True)
async def test_http_replay_and_cross_session_cache(gateway_process):
    gateway = gateway_process
    async with httpx.AsyncClient(base_url=gateway.url, headers=gateway.admin, trust_env=False) as admin:
        sessions = []
        for index in range(2):
            response = await admin.post("/admin/sessions", json={"run_id": "httpcache",
                "task_id": f"synthetic_{index}_task0", "group": "G2"})
            assert response.status_code == 201
            sessions.append(response.json()["session"])
        async with httpx.AsyncClient(headers=gateway.agent, trust_env=False) as http:
            async with streamable_http_client(gateway.url + "/mcp", http_client=http) as (rx, tx, _):
                async with ClientSession(rx, tx) as client:
                    await client.initialize()
                    async def seg(token):
                        response = await client.call_tool("seg_building_damage", {"session": token,
                            "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
                        return json.loads(response.content[0].text)
                    first = await seg(sessions[0])
                    assert first["status"] == "ok" and await seg(sessions[0]) == first
                    second = await seg(sessions[1])
                    assert second["status"] == "ok" and second["step"] == 0
        records = []
        for i in range(2):
            path = gateway.root / f"runs_root/httpcache/synthetic_{i}_task0/a1/calls.jsonl"
            records.append([ToolCallRecord.model_validate_json(row) for row in path.read_text().splitlines()])
        assert [r.status for r in records[0]] == ["SUCCEEDED", "REPLAYED"]
        assert records[0][1].step_idx == 1 and records[0][1].observation["step"] == 0
        assert records[0][0].executed and not records[0][0].metrics.cache_hit
        assert not records[1][0].executed and records[1][0].metrics.cache_hit
        assert records[0][0].cache_key == records[1][0].cache_key
        assert str(gateway.root) not in json.dumps(second)
