"""Real executor persistence, conditional empties, provenance and forged results."""

import json
from pathlib import Path

import pytest

from ddagent.gateway.sessions import NewSession, SessionStore
from ddagent.hashing import sha256_file_uncached
from tests.helpers.spatial_stats_v2 import segment, vectorize
from tests.helpers.vector_analysis_v2 import setup

pytestmark = pytest.mark.anyio


async def create(case, group="G3", pixel=False):
    if pixel:
        path = case.paths.public_tasks / "dev/synthetic_0_task0.json"
        task = json.loads(path.read_text(encoding="utf-8"))
        task["input_handles"]["@in.pre_image.image_path"]["rel_path"] = "post_opt.png"
        task["input_handles"]["@in.post_image.image_path"]["rel_path"] = "post_opt.png"
        path.write_text(json.dumps(task), encoding="utf-8")
    state, _ = await case.store.create(NewSession(run_id="vector-analysis", task_id="synthetic_0_task0", group=group))
    return state


async def call(case, state, name, **args):
    return await case.executor.handle_call(name, {"session": state.session, **args})


async def vectors(case, state):
    return await vectorize(case, state, await segment(case, state))


async def filtered(case, state, vector, threshold):
    result = await call(case, state, "vec_filter_by_area", vector_path=vector,
                        min_area_m2=threshold, pixel_size_m=.8)
    assert result["status"] == "ok", result
    return result["artifacts"][0]["handle"]


@pytest.mark.parametrize("pixel", [False, True])
@pytest.mark.parametrize("reference", ["omitted", "null", "original"])
async def test_centroid_optional_reference_and_reload(gateway_case, pixel, reference):
    c = setup(gateway_case)
    state = await create(c, pixel=pixel)
    await c.bridge.start()
    try:
        vector = await vectors(c, state)
        extra = {} if reference == "omitted" else {"raster_path": None if reference == "null" else "@in.pre_image.image_path"}
        result = await call(c, state, "vec_centroid", vector_path=vector, feature_idx=-1, **extra)
        if pixel and reference == "original":
            assert result["status"] == "rejected" and result["error"]["code"] == "E-04"
            return
        assert result["status"] == "ok", result
        assert ("longitude" in result["result"]) == (not pixel)
        assert ("pixel_row" in result["result"]) == (pixel or reference == "original")
        again = await call(c, state, "vec_centroid", vector_path=vector, feature_idx=-1, **extra)
        assert again == result and c.store.calls[state.session][-1].status == "REPLAYED"
        await c.store.close(state.session, "done")
        restored = SessionStore(c.config, c.paths)
        restored.load()
        assert restored.calls[state.session][-2].raw_output == c.store.calls[state.session][-2].raw_output
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("pixel", [False, True])
async def test_filter_clip_and_individual_empty_branches_preserve_inputs(gateway_case, pixel):
    c = setup(gateway_case)
    state = await create(c, pixel=pixel)
    await c.bridge.start()
    try:
        vector = await vectors(c, state)
        original = c.store.artifacts[state.session][vector]
        digest = sha256_file_uncached(original.path)
        nonempty = await filtered(c, state, vector, 0)
        # A disjoint ROI is produced by translating a copied synthetic committed
        # vector and giving it a new receipt identity before any consuming call.
        from ddagent.dora_bridge.dora_compat import _read_vector_no_default_crs
        roi = await filtered(c, state, nonempty, 0)
        roi_record = c.store.artifacts[state.session][roi]
        layer = _read_vector_no_default_crs(roi_record.path)
        layer.geometry = layer.geometry.translate(xoff=1000000)
        data = json.loads(layer.to_json())
        if pixel:
            data.pop("crs", None)
        Path(roi_record.path).write_text(json.dumps(data), encoding="utf-8")
        roi_record.sha256 = sha256_file_uncached(roi_record.path)
        clipped_empty = await call(c, state, "vec_clip", vector_path=vector, roi_vector_path=roi)
        assert clipped_empty["status"] == "ok", clipped_empty
        empty = clipped_empty["artifacts"][0]["handle"]
        assert c.store.artifacts[state.session][empty].valid_empty
        echoed = await call(c, state, "vec_filter_by_area", vector_path=empty, min_area_m2=5, pixel_size_m=.3)
        assert echoed["status"] == "ok", echoed
        assert echoed["result"]["vector_path"] == empty
        assert echoed["artifacts"][0]["handle"] != empty
        assert Path(c.store.artifacts[state.session][empty].path).is_file()
        assert any("input echo" in w for w in c.store.artifacts[state.session][echoed["artifacts"][0]["handle"]].warnings)
        for left, right in ((nonempty, nonempty), (empty, nonempty), (nonempty, empty)):
            clipped = await call(c, state, "vec_clip", vector_path=left, roi_vector_path=right)
            assert clipped["status"] == "ok", clipped
            artifact = c.store.artifacts[state.session][clipped["artifacts"][0]["handle"]]
            assert artifact.valid_empty == (empty in {left, right})
            assert {i.handle for i in artifact.inputs} == {left, right}
            assert artifact.frame == original.frame
        center = await call(c, state, "vec_centroid", vector_path=empty)
        assert center["status"] == "ok" and center["result"]["centroid_x"] is None
        assert any(e["code"] == "E-07" for e in center["notes"])
        assert sha256_file_uncached(original.path) == digest
        if pixel:
            record = next(r for r in c.store.calls[state.session] if r.tool == "vec.filter_by_area")
            assert record.resolved_args["pixel_size_m"] == .3
            assert record.llm_raw_args["pixel_size_m"] == .8
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("index,code", [(True, "E-01"), (0.5, "E-01"), (-2, "E-15"), (100000, "E-15")])
async def test_feature_index_is_strict_and_bounded(gateway_case, index, code):
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        result = await call(c, state, "vec_centroid", vector_path=await vectors(c, state), feature_idx=index)
        assert result["status"] == "rejected" and result["error"]["code"] == code
        assert not c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group,status", [("G3", "rejected"), ("G1", "ok")])
async def test_pixel_attributes_cannot_override_source_gsd(gateway_case, group, status):
    c = setup(gateway_case)
    state = await create(c, group=group, pixel=True)
    await c.bridge.start()
    try:
        vector = await vectors(c, state)
        record = c.store.artifacts[state.session][vector]
        data = json.loads(Path(record.path).read_text(encoding="utf-8"))
        for feature in data["features"]:
            feature["properties"]["pixel_size_m"] = 9
        Path(record.path).write_text(json.dumps(data), encoding="utf-8")
        record.sha256 = sha256_file_uncached(record.path)  # Simulate a genuine but inconsistent producer receipt.
        result = await call(c, state, "vec_filter_by_area", vector_path=vector, min_area_m2=0, pixel_size_m=.3)
        assert result["status"] == status, result
        last = c.store.calls[state.session][-1]
        assert any(e.check == "P6" and e.code == "E-04" for e in last.guard_events + last.shadow_events)
        assert last.executed == (group == "G1")
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("mode", ["centroid", "centroid_extra", "clip_count", "clip_null", "filter_geometry"])
async def test_forged_results_never_commit(gateway_case, monkeypatch, mode):
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        vector = await vectors(c, state)
        original = c.bridge._execute
        def forged(tool, args, directory, hooks):
            raw = original(tool, args, directory, hooks)
            if tool == "vec.centroid":
                raw["longitude" if mode == "centroid" else "pixel_row"] = 12345
            elif tool == "vec.clip":
                if mode == "clip_count":
                    raw["output_count"] = 12345
                else:
                    raw.update(clip_path=None, output_count=0, note="Empty ROI; no clip region.")
            elif tool == "vec.filter_by_area":
                path = Path(raw["vector_path"])
                data = json.loads(path.read_text(encoding="utf-8"))
                data["features"] = []
                path.write_text(json.dumps(data), encoding="utf-8")
            return raw
        monkeypatch.setattr(c.bridge, "_execute", forged)
        if mode.startswith("centroid"):
            result = await call(c, state, "vec_centroid", vector_path=vector)
        elif mode.startswith("clip"):
            result = await call(c, state, "vec_clip", vector_path=vector, roi_vector_path=vector)
        else:
            result = await call(c, state, "vec_filter_by_area", vector_path=vector, min_area_m2=0, pixel_size_m=.3)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16", result
        assert not c.store.calls[state.session][-1].outputs
    finally:
        await c.bridge.stop()


async def test_native_filter_all_removed_phantom_features_fail_closed(gateway_case):
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        vector = await vectors(c, state)
        result = await call(c, state, "vec_filter_by_area", vector_path=vector,
                            min_area_m2=1e12, pixel_size_m=.3)
        # Fixed DORA reindexes the empty GeoDataFrame when assigning the full
        # pixel_size_m Series. Null-geometry rows must not become valid evidence.
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert not c.store.calls[state.session][-1].outputs
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group,status", [("G3", "rejected"), ("G1", "failed")])
@pytest.mark.parametrize("tool", ["vec_centroid", "vec_filter_by_area", "vec_clip"])
async def test_raw_input_vector_does_not_crash_or_gain_derived_provenance(gateway_case, group, status, tool):
    c = setup(gateway_case)
    state = await create(c, group=group)
    await c.bridge.start()
    try:
        args = {"vector_path": "@in.osm.image_path"}
        if tool == "vec_filter_by_area":
            args.update(min_area_m2=0, pixel_size_m=.3)
        elif tool == "vec_clip":
            args["roi_vector_path"] = "@in.osm.image_path"
        result = await call(c, state, tool, **args)
        assert result["status"] == status, result
        assert not c.store.calls[state.session][-1].outputs
    finally:
        await c.bridge.stop()


async def test_new_coordinates_cannot_bypass_answer_chain_but_filtered_stats_can(gateway_case, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "synthetic-signing-secret-" * 3)
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        vector = await vectors(c, state)
        center = await call(c, state, "vec_centroid", vector_path=vector)
        rejected = await call(c, state, "task_submit_answer", answer={"area": center["result"]["latitude"]},
                              evidence={"area": f"@s{center['step']}.latitude"})
        assert rejected["result"]["verdict"] == "rejected"
        filtered_vector = await filtered(c, state, vector, 0)
        maximum = await call(c, state, "vec_max_polygon", vector_path=filtered_vector, topk=1)
        assert maximum["status"] == "ok", maximum
        accepted = await call(c, state, "task_submit_answer", answer={"area": maximum["result"]["max_area_m2"]},
                             evidence={"area": f"@s{maximum['step']}.max_area_m2"})
        assert accepted["status"] == "ok", accepted
        assert accepted["result"]["verdict"] == "accepted", accepted
    finally:
        await c.bridge.stop()


async def test_empty_roi_union_is_distinct_from_empty_feature_collection(gateway_case):
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        vector = await vectors(c, state)
        roi = await filtered(c, state, vector, 0)
        receipt = c.store.artifacts[state.session][roi]
        data = json.loads(Path(receipt.path).read_text(encoding="utf-8"))
        for feature in data["features"]:
            feature["geometry"] = None
        Path(receipt.path).write_text(json.dumps(data), encoding="utf-8")
        receipt.sha256 = sha256_file_uncached(receipt.path)
        result = await call(c, state, "vec_clip", vector_path=vector, roi_vector_path=roi)
        assert result["status"] == "ok", result
        assert result["result"]["note"] == "ROI geometry empty after union."
        assert c.store.artifacts[state.session][result["artifacts"][0]["handle"]].valid_empty
    finally:
        await c.bridge.stop()
