"""Spatial counts and maxima keep typed receipts, classes, GSD and A2 provenance."""

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio

from ddagent.gateway.evidence import scope_of
from ddagent.gateway.sessions import NewSession, SessionStore
from ddagent.guards.answer import AnswerLedger, check_answer
from ddagent.ledger.handles import HandleRegistry
from tests.helpers.spatial_stats_v2 import segment, setup, vectorize

pytestmark = pytest.mark.anyio


async def test_count_and_maximum_submit_with_full_damage_chain_and_survive_reload(gateway_case, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "synthetic-spatial-signing-" * 2)
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="spatial-stats", task_id="synthetic_0_task0", group="G3"))
    c.store.task(state).answer_fields = {"count": "scalar_count", "area": "scalar_continuous"}
    await c.bridge.start()
    try:
        mask = await segment(c, state)
        counted = await c.executor.handle_call("ras_count_pixels", {"session": state.session, "mask_path": mask, "classes": [3]})
        assert counted["status"] == "ok", counted
        receipt = c.store.artifacts[state.session][mask]
        with rasterio.open(receipt.path) as src:
            expected = int(np.count_nonzero(src.read(1) == 3))
        assert counted["result"]["total"] == counted["result"]["counts"]["3"] == expected
        vector = await vectorize(c, state, mask)
        args = {"session": state.session, "vector_path": vector, "topk": 2}
        maximum = await c.executor.handle_call("vec_max_polygon", args)
        assert maximum["status"] == "ok", maximum
        source = c.store.artifacts[state.session][vector]
        features = json.loads(Path(source.path).read_text(encoding="utf-8"))["features"]
        areas = [feature["properties"]["area_m2"] for feature in features]
        assert maximum["result"]["max_area_m2"] == pytest.approx(max(areas))
        assert maximum["result"]["total_polygons"] == len(features)
        again = await c.executor.handle_call("vec_max_polygon", args)
        assert again["step"] == maximum["step"] and c.store.calls[state.session][-1].status == "REPLAYED"
        answer = {"count": expected, "area": maximum["result"]["max_area_m2"]}
        refs = {"count": "@s1.total", "area": "@s3.max_area_m2"}
        submitted = await c.executor.handle_call("task_submit_answer", {"session": state.session, "answer": answer, "evidence": refs})
        assert submitted["result"]["verdict"] == "accepted", submitted
        await c.store.close(state.session, "done")
        recovered = SessionStore(c.config, c.paths)
        recovered.load()
        ledger = AnswerLedger(HandleRegistry(recovered.inputs[state.session], recovered.artifacts[state.session]),
                              c.contracts.tools, scope_of(state))
        assert not check_answer(answer, refs, {"count": "scalar_count", "area": "scalar_continuous"},
                                ledger, recovered.calls[state.session]).violations
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("classes,code", [([], "E-02"), ([99], "E-02"), ([True], "E-01")])
async def test_counts_require_declared_mask_classes(gateway_case, classes, code):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="count-classes", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        mask = await segment(c, state)
        result = await c.executor.handle_call("ras_count_pixels", {"session": state.session, "mask_path": mask, "classes": classes})
        assert result["status"] == "rejected" and result["error"]["code"] == code
        assert not c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()


async def test_count_deduplicates_classes_and_rejects_original_image(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="count-dedupe", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        mask = await segment(c, state)
        result = await c.executor.handle_call("ras_count_pixels", {"session": state.session, "mask_path": mask, "classes": [3, 3]})
        assert result["status"] == "ok" and result["result"]["classes"] == [3]
        call = c.store.calls[state.session][-1]
        assert call.llm_raw_args["classes"] == [3, 3] and call.resolved_args["classes"] == [3]
        assert any(event.check == "P5" and event.action == "rewrite" for event in call.guard_events)
        # No count from an original optical image may masquerade as a mask stat.
        wrong = await c.executor.handle_call("ras_count_pixels", {"session": state.session,
            "mask_path": "@in.post_image.image_path", "classes": [3]})
        assert wrong["status"] == "rejected" and wrong["error"]["code"] == "E-05"
    finally:
        await c.bridge.stop()


async def test_maximum_binds_pixel_gsd_from_original_image_receipt(gateway_case):
    from PIL import Image

    c = setup(gateway_case)
    # Strip georeferencing only in this test's copied resources, before receipts.
    for name in ("pre_opt.tif", "post_opt.tif"):
        path = c.paths.data_public / "images" / name
        with Image.open(path) as image:
            pixels = np.array(image)
        Image.fromarray(pixels).save(path)
    state, _ = await c.store.create(NewSession(run_id="pixel-gsd", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        vector = await vectorize(c, state, await segment(c, state))
        result = await c.executor.handle_call("vec_max_polygon", {"session": state.session,
            "vector_path": vector, "pixel_size_m": 99})
        assert result["status"] == "ok", result
        call = c.store.calls[state.session][-1]
        assert call.resolved_args["pixel_size_m"] == .3
        assert any(event.check == "P6" and event.action == "rewrite" for event in call.guard_events)
        assert result["result"]["max_area_m2"] == pytest.approx(result["result"]["max_pixel_count"] * .3**2)
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("fault,code", [("stub", "E-06"), ("missing_input_note", "E-14")])
async def test_new_spatial_failure_is_persisted_without_published_values(gateway_case, fault, code):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="spatial-failure", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        mask = await segment(c, state)
        c.bridge.fault = {"ras.count_pixels": {fault: "synthetic error" if fault == "stub" else True}}
        result = await c.executor.handle_call("ras_count_pixels", {"session": state.session, "mask_path": mask, "classes": [3]})
        assert result["status"] == "failed" and result["error"]["code"] == code
        assert "artifacts" not in result and result["result"] is None
        assert c.store.calls[state.session][-1].status == "FAILED" and not c.store.calls[state.session][-1].outputs
        assert len((c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("topk,code", [(True, "E-01"), (1.5, "E-01"), (0, "E-15"), (-1, "E-15")])
async def test_maximum_enforces_integer_positive_topk(gateway_case, topk, code):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="max-topk", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        vector = await vectorize(c, state, await segment(c, state))
        result = await c.executor.handle_call("vec_max_polygon", {"session": state.session,
            "vector_path": vector, "topk": topk})
        assert result["status"] == "rejected" and result["error"]["code"] == code
        assert not c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()


async def test_maximum_requires_committed_derived_vector_in_this_bundle(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="max-origin", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        maximum = await c.executor.handle_call("vec_max_polygon", {"session": state.session, "vector_path": "@in.osm.image_path"})
        assert maximum["status"] == "rejected" and maximum["error"]["code"] == "E-05"
        assert any(event.check == "P4" for event in c.store.calls[state.session][-1].guard_events)
        assert not c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()


async def test_nullable_pixel_metadata_is_allowed_but_non_damage_ancestry_cannot_pass_a2(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="max-nullable", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        buffered = await c.executor.handle_call("vec_buffer", {"session": state.session,
            "vector_path": "@in.osm.image_path", "meter": 1})
        assert buffered["status"] == "ok", buffered
        maximum = await c.executor.handle_call("vec_max_polygon", {"session": state.session,
            "vector_path": buffered["result"]["buffer_path"]})
        assert maximum["status"] == "ok" and maximum["result"]["max_pixel_count"] is None
        submitted = await c.executor.handle_call("task_submit_answer", {"session": state.session,
            "answer": {"area": maximum["result"]["max_area_m2"]}, "evidence": {"area": "@s1.max_area_m2"}})
        assert submitted["result"]["verdict"] == "rejected"
        assert any(event.check == "A2" for event in c.store.submits[state.session][-1].events)
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group,status", [("G1", "ok"), ("G2", "rejected")])
async def test_missing_pixel_gsd_is_same_shadow_violation_or_enforced_rejection(gateway_case, group, status):
    from PIL import Image

    c = setup(gateway_case)
    for name in ("pre_opt.tif", "post_opt.tif"):
        path = c.paths.data_public / "images" / name
        with Image.open(path) as image:
            pixels = np.array(image)
        Image.fromarray(pixels).save(path)
    task_path = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    task = json.loads(task_path.read_text(encoding="utf-8"))
    for role in ("pre_image", "post_image"):
        task["metadata"]["input_data"][role].pop("pixel_size_m")
    task_path.write_text(json.dumps(task) + "\n", encoding="utf-8")
    state, _ = await c.store.create(NewSession(run_id="missing-pixel-gsd", task_id="synthetic_0_task0", group=group))
    await c.bridge.start()
    try:
        vector = await vectorize(c, state, await segment(c, state))
        maximum = await c.executor.handle_call("vec_max_polygon", {"session": state.session,
            "vector_path": vector, "pixel_size_m": .3})
        assert maximum["status"] == status, maximum
        call = c.store.calls[state.session][-1]
        events = call.shadow_events if group == "G1" else call.guard_events
        assert any(event.check == "P6" and event.action == "reject" and event.code == "E-04" for event in events)
        assert call.executed == (group == "G1")
    finally:
        await c.bridge.stop()


async def test_legitimate_zero_mask_statistics_keep_valid_empty_lineage(gateway_case, monkeypatch):
    from ddagent.dora_bridge.fake_bridge import FakeBridge

    monkeypatch.setenv("DDA_SIGNING_SECRET", "synthetic-empty-signing-" * 2)
    c = setup(gateway_case)

    class ZeroMaskBridge(FakeBridge):
        def _segment(self, tool, args, directory):
            result = super()._segment(tool, args, directory)
            with rasterio.open(result["mask_path"], "r+") as target:
                target.write(np.zeros((target.height, target.width), dtype="uint8"), 1)
            return result

    c.bridge = ZeroMaskBridge(c.paths.bridge_tmp)
    c.executor.bridge = c.bridge
    state, _ = await c.store.create(NewSession(run_id="zero-stats", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        mask = await segment(c, state)
        counted = await c.executor.handle_call("ras_count_pixels", {"session": state.session,
            "mask_path": mask, "classes": [3]})
        assert counted["status"] == "ok" and counted["result"]["total"] == 0
        vector = await vectorize(c, state, mask)
        maximum = await c.executor.handle_call("vec_max_polygon", {"session": state.session, "vector_path": vector})
        assert maximum["status"] == "ok", maximum
        assert maximum["result"]["max_area_m2"] == maximum["result"]["total_polygons"] == 0
        assert maximum["result"]["topk_polygons"] == []
        assert c.store.artifacts[state.session][vector].valid_empty
        answer = await c.executor.handle_call("task_submit_answer", {"session": state.session,
            "answer": {"area": 0}, "evidence": {"area": "@s3.max_area_m2"}})
        assert answer["result"]["verdict"] == "accepted", answer
    finally:
        await c.bridge.stop()


async def test_missing_committed_vector_is_rejected_before_native_empty_fallback(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="max-missing", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        vector = await vectorize(c, state, await segment(c, state))
        Path(c.store.artifacts[state.session][vector].path).unlink()
        maximum = await c.executor.handle_call("vec_max_polygon", {"session": state.session, "vector_path": vector})
        assert maximum["status"] == "rejected" and maximum["error"]["code"] == "E-05"
        assert not c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("alias,args", [("ras_count_pixels", {"mask_path": "@in.post_image.image_path", "classes": [3]}),
    ("vec_max_polygon", {"vector_path": "@in.osm.image_path"})])
async def test_original_v1_still_denies_new_spatial_tools(gateway_case, alias, args):
    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="spatial-legacy", task_id="synthetic_0_task0", group="G2"))
    result = await c.executor.handle_call(alias, {"session": state.session, **args})
    assert result["status"] == "rejected" and result["error"]["code"] == "E-01"
