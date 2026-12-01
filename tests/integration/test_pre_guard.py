"""Pre-Guard execution, audit and public replay boundary on loopback/synthetic data."""

import json

import httpx
import numpy as np
import pytest
import rasterio

from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}


@pytest.mark.anyio
@pytest.mark.parametrize("group", ["G1", "G2"])
async def test_area_without_classes_preserves_profile_behavior(answer_gateway, group):
    c = answer_gateway
    state = await c.create(group)
    seg = await c.call(state, "seg_building_damage", **SEG)
    assert seg["status"] == "ok"
    mask = seg["result"]["mask_path"]
    area = await c.call(state, "ras_area", mask_path=mask, pixel_size_m=.3)
    call = c.store.calls[state.session][-1]
    assert "classes" not in call.llm_raw_args
    if group == "G2":
        assert area["status"] == "rejected" and area["error"]["code"] == "E-02"
        assert call.guard_events[-1].check == "P5" and not call.executed
    else:
        assert area["status"] == "ok" and call.executed
        with rasterio.open(c.store.artifacts[state.session][mask].path) as src:
            values = src.read(1)
        assert 0 in values and len(np.unique(values)) > 2
        count = np.count_nonzero(values)
        assert area["result"]["pixel_count"] == count
        assert area["result"]["area_m2"] == pytest.approx(count * .3 ** 2)


@pytest.mark.anyio
@pytest.mark.parametrize("profile_group", ["G2", "G3"])
@pytest.mark.parametrize("change,code,check", [("sar", "E-13", "P2"), ("shape", "E-13", "P2"),
                                              ("swapped", "E-13", "P3"), ("raw_raster", "E-05", "P4"),
                                              ("zero", "E-15", "P8")])
async def test_enforced_rejection_never_calls_bridge_and_is_durable(gateway_case, profile_group, change, code, check):
    c = gateway_case
    manifest = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    task = json.loads(manifest.read_text(encoding="utf-8"))
    if change == "sar":
        task["metadata"]["input_data"]["post_image"]["modality"] = "sar"
    elif change == "shape":
        task["input_handles"]["@in.post_image.image_path"]["rel_path"] = "post_opt_48.tif"
    manifest.write_text(json.dumps(task), encoding="utf-8")
    state, _ = await c.store.create(NewSession(run_id="pre", task_id="synthetic_0_task0", group=profile_group))
    alias, args = "seg_building_damage", dict(SEG)
    if change == "swapped":
        args["pre_image_path"], args["post_image_path"] = args["post_image_path"], args["pre_image_path"]
    elif change == "raw_raster":
        alias, args = "ras_area", {"mask_path": "@in.pre_image.image_path", "pixel_size_m": .3, "classes": [3]}
    elif change == "zero":
        alias, args = "calc_div", {"a": 1, "b": 0}
    async def forbidden(*args, **kwargs):
        raise AssertionError("rejected calls must not reach Bridge")
    c.bridge.call = forbidden
    obs = await c.executor.handle_call(alias, {"session": state.session, **args})
    assert obs["status"] == "rejected" and obs["error"]["code"] == code
    call = c.store.calls[state.session][-1]
    assert call.guard_events[-1].check == check and not call.executed and call.idempotency_key is None
    assert call.resolved_args is None and not c.store.artifacts[state.session]
    disk = json.loads((c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8"))
    assert disk["observation"] == obs and disk["guard_events"][-1]["check"] == check
    if change == "sar":
        assert obs["hint"]["available_tools"]["optical+sar"] == "seg_building_damage_opt_sar"
    elif change == "raw_raster":
        assert "@in.pre_image.image_path" in obs["hint"]["available_handles"]


@pytest.mark.anyio
async def test_replay_profile_string_cannot_enable_raw_paths(gateway_case):
    c = gateway_case
    # Even a configured public group pointing at replay has no raw-path grant.
    c.config.group_profiles.G2 = "replay"
    state, _ = await c.store.create(NewSession(run_id="public-replay", task_id="synthetic_0_task0", group="G2"))
    args = {name: r.abs_path for name, r in [("pre_image_path", next(r for r in c.store.inputs[state.session]
        if r.role == "pre_image")), ("post_image_path", next(r for r in c.store.inputs[state.session] if r.role == "post_image"))]}
    obs = await c.executor.handle_call("seg_building_damage", {"session": state.session, **args})
    assert obs["status"] == "rejected" and obs["error"]["code"] == "E-05"
    internal = Executor(c.config, c.contracts, c.store, c.bridge, internal_replay=True)
    await c.bridge.start()
    try:
        good = await internal.handle_call("seg_building_damage", {"session": state.session, **args})
        assert good["status"] == "ok" and not c.store.calls[state.session][-1].shadow_events
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_admin_rgold_and_profile_payload_do_not_grant_raw_access(gateway_process):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    g = gateway_process
    with httpx.Client(headers=g.admin, trust_env=False) as admin:
        invalid = admin.post(g.url + "/admin/sessions", json={"run_id": "deny-profile", "task_id": "synthetic_0_task0",
            "group": "RGOLD", "client": "rgold", "profile": "replay", "internal_replay": True})
        assert invalid.status_code == 400
        created = admin.post(g.url + "/admin/sessions", json={"run_id": "public-replay", "task_id": "synthetic_0_task0",
            "group": "RGOLD", "client": "rgold"})
        assert created.status_code == 201 and created.json()["profile"] == "replay"
        token = created.json()["session"]
        async with httpx.AsyncClient(headers=g.agent, trust_env=False) as http:
            async with streamable_http_client(g.url + "/mcp", http_client=http) as (rx, tx, _):
                async with ClientSession(rx, tx) as client:
                    await client.initialize()
                    for paths in [
                        {"pre_image_path": str(g.root / "public/images/pre_opt.tif"),
                         "post_image_path": str(g.root / "public/images/post_opt.tif")},
                        {"pre_image_path": "C:/private/never-open.tif", "post_image_path": "https://example.invalid/a.tif"},
                    ]:
                        result = await client.call_tool("seg_building_damage", {"session": token, **paths})
                        assert not result.isError
                        obs = json.loads(result.content[0].text)
                        assert obs["status"] == "rejected" and obs["error"]["code"] == "E-05"
        closed = admin.post(g.url + f"/admin/sessions/{token}/close", json={"reason": "aborted"})
        assert closed.status_code == 200


@pytest.mark.anyio
async def test_cache_rederives_gsd_from_this_sessions_input_receipt(gateway_case):
    c = gateway_case
    (c.paths.data_public / "checkpoints/seg_building_damage.safetensors").write_bytes(b"fabricated checkpoint")
    manifest = c.paths.public_tasks / "dev/synthetic_1_task0.json"
    task = json.loads(manifest.read_text(encoding="utf-8"))
    task["metadata"]["input_data"]["pre_image"]["pixel_size_m"] = .4
    manifest.write_text(json.dumps(task), encoding="utf-8")
    states = [(await c.store.create(NewSession(run_id="gsd-cache", task_id=f"synthetic_{i}_task0", group="G2")))[0]
              for i in range(2)]
    await c.bridge.start()
    try:
        for s in states:
            assert (await c.executor.handle_call("seg_building_damage", {"session": s.session, **SEG}))["status"] == "ok"
        assert c.store.calls[states[1].session][0].metrics.cache_hit
        assert [c.store.artifacts[s.session]["@s0.mask_path"].gsd_m for s in states] == [.3, .4]
        obs = await c.executor.handle_call("ras_area", {"session": states[1].session, "mask_path": "@s0.mask_path",
                                                    "classes": [3], "pixel_size_m": .8})
        record = c.store.calls[states[1].session][-1]
        assert obs["status"] == "ok" and record.resolved_args["pixel_size_m"] == .4
        assert [e.action for e in record.guard_events] == ["warn", "rewrite"]
        assert len(obs["notes"]) == 2
    finally:
        await c.bridge.stop()
