"""Q1–Q5 through the executor, using only synthetic FakeBridge outputs."""

import json
import os
import time
from pathlib import Path

import numpy as np
import pytest
import rasterio

from ddagent.gateway.sessions import NewSession

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}


@pytest.fixture
async def post_case(gateway_case):
    c = gateway_case
    c.state, _ = await c.store.create(NewSession(run_id="post", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    yield c
    await c.bridge.stop()


async def invoke(c, alias="seg_building_damage", **args):
    return await c.executor.handle_call(alias, {"session": c.state.session, **(args or SEG)})


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["stale", "shape", "dtype", "values", "classes", "missing_key", "null_value", "outside", "zero_bytes"])
async def test_invalid_mask_or_envelope_fails_without_handles(post_case, mode):
    c = post_case
    original = c.bridge.call

    async def corrupt(*args, **kwargs):
        result = await original(*args, **kwargs)
        path = Path(result.parsed["mask_path"])
        if mode == "stale":
            os.utime(path, (time.time() - 30, time.time() - 30))
        elif mode in {"shape", "dtype", "values"}:
            with rasterio.open(path) as src:
                data, profile = src.read(1), src.profile
            if mode == "shape":
                data = data[:32]
                profile["height"] = 32
            if mode == "dtype":
                data = data.astype(np.uint16)
                profile["dtype"] = "uint16"
            if mode == "values":
                data[0, 0] = 7
            with rasterio.open(path, "w", **profile) as dst:
                dst.write(data, 1)
        elif mode == "classes":
            result.parsed["classes"]["7"] = "fabricated"
        elif mode == "missing_key":
            del result.parsed["mask_path"]
        elif mode == "outside":
            result.parsed["mask_path"] = str(c.paths.data_public / "images/pre_opt.tif")
        elif mode == "zero_bytes":
            path.write_bytes(b"")
        else:
            result.parsed["mask_path"] = None
        return result
    c.bridge.call = corrupt
    result = await invoke(c)
    assert result["status"] == "failed" and result["error"]["code"] == "E-16"
    assert not c.store.artifacts[c.state.session]


@pytest.mark.anyio
async def test_zero_mask_and_filtered_empty_vector_have_provenance(post_case):
    c = post_case
    original = c.bridge.call

    async def zero(*args, **kwargs):
        result = await original(*args, **kwargs)
        if args[0].startswith("seg."):
            with rasterio.open(result.parsed["mask_path"], "r+") as dst:
                dst.write(np.zeros((64, 64), dtype="uint8"), 1)
        return result
    c.bridge.call = zero
    result = await invoke(c)
    assert result["artifacts"][0]["valid_empty"]
    assert any(e["code"] == "E-07" for e in result["notes"])
    vector = await invoke(c, "ras_vectorize", mask_path="@s0.mask_path", classes=[3], pixel_size_m=.3)
    assert vector["status"] == "ok" and vector["result"]["total_area_m2"] is None
    assert vector["artifacts"][0]["valid_empty"]
    buffered = await invoke(c, "vec_buffer", vector_path="@s1.vector_path", meter=1.)
    assert buffered["status"] == "ok" and buffered["result"]["buffer_path"] is None
    artifact = c.store.artifacts[c.state.session]["@s2.buffer_path"]
    assert artifact.valid_empty and artifact.feature_count == 0 and artifact.warnings
    assert json.loads(Path(artifact.path).read_text())["features"] == []
    # Every relevant input must carry emptiness: one empty and one nonempty is insufficient.
    # Different world CRS only warn at P7, so Q1 still checks the empty note.
    invalid = await invoke(c, "vec_intersect", vector_a_path="@s1.vector_path", vector_b_path="@in.osm.image_path")
    assert invalid["error"]["code"] == "E-14"
    valid = await invoke(c, "vec_intersect", vector_a_path="@s1.vector_path", vector_b_path="@s2.buffer_path")
    assert valid["status"] == "ok" and valid["result"]["intersection_area_m2"] is None


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["forged_empty", "missing_input", "null_stat", "missing_area", "null_calculable"])
async def test_q005_does_not_relax_other_fields_or_trust_notes(post_case, mode):
    c = post_case
    seg = await invoke(c)
    assert seg["status"] == "ok"
    original = c.bridge.call

    async def corrupt(*args, **kwargs):
        result = await original(*args, **kwargs)
        if mode == "forged_empty":
            result.parsed = {"tool": "vec.buffer", "buffer_path": None,
                             "note": "prefix Empty input; no features to buffer. suffix"}
        elif mode == "missing_input":
            result.parsed["note"] = "prefix No input data available; returning empty result. suffix"
        elif mode == "null_stat":
            result.parsed["pixel_count"] = None
        elif mode == "missing_area":
            result.parsed.pop("total_area_m2")
        else:
            result.parsed["total_area_m2"] = None
        return result
    c.bridge.call = corrupt
    if mode == "forged_empty":
        result = await invoke(c, "vec_buffer", vector_path="@in.osm.image_path", meter=1.)
    elif mode in {"null_stat", "missing_input"}:
        result = await invoke(c, "ras_area", mask_path="@s0.mask_path", pixel_size_m=.3, classes=[3])
    else:
        result = await invoke(c, "ras_vectorize", mask_path="@s0.mask_path", pixel_size_m=.3, classes=[3])
    assert result["error"]["code"] == ("E-14" if mode in {"forged_empty", "missing_input"} else "E-16")
    assert len(c.store.artifacts[c.state.session]) == 1


@pytest.mark.anyio
async def test_warn_key_keeps_result_and_base_notes_empty(post_case):
    c = post_case
    await invoke(c)
    result = await invoke(c, "vec_connected_components", vector_path="@s0.mask_path")
    assert result["status"] == "rejected" and result["error"]["code"] == "E-05"
    assert c.store.calls[c.state.session][-1].guard_events[-1].check == "P4"
    c.state.profile = "base"
    result = await invoke(c, "vec_connected_components", vector_path="@s0.mask_path")
    assert result["status"] == "ok" and result["result"]["count"] > 0 and result["notes"] == []
    assert any(e.code == "E-08" for e in c.store.calls[c.state.session][-1].guard_events)
    assert any(e.check == "P4" for e in c.store.calls[c.state.session][-1].shadow_events)
    result = await invoke(c, "vec_connected_components", vector_path="@in.pre_image.image_path")
    assert result["status"] == "ok" and result["notes"] == []
    assert any(e.code == "E-08" for e in c.store.calls[c.state.session][-1].guard_events)


@pytest.mark.anyio
async def test_q005_nonempty_pixel_intersection_and_calculable_negative(post_case):
    c = post_case
    c.state.profile = "base"  # Direct Q-005 semantics without P6 injecting a known GSD.
    seg = await invoke(c, "seg_building_damage_opt_sar", **SEG)
    assert seg["status"] == "ok"
    vector = await invoke(c, "ras_vectorize", mask_path="@s0.mask_path", classes=[3])
    assert vector["status"] == "ok" and vector["result"]["count"] > 0
    # Fixed DORA writes 0, not null, for nonempty pixel vectorize without GSD.
    assert vector["result"]["total_area_m2"] == 0
    artifact = c.store.artifacts[c.state.session]["@s1.vector_path"]
    assert artifact.frame == "pixel:@in.pre_image.image_path" and not artifact.file_georeferenced
    inter = await invoke(c, "vec_intersect", vector_a_path=artifact.handle, vector_b_path=artifact.handle)
    assert inter["status"] == "ok" and inter["result"]["intersection_count"] > 0
    assert inter["result"]["intersection_area_m2"] is None
    original = c.bridge.call
    async def forged_null(*args, **kwargs):
        result = await original(*args, **kwargs)
        result.parsed["intersection_area_m2"] = None
        return result
    c.bridge.call = forged_null
    calculable = await invoke(c, "vec_intersect", vector_a_path=artifact.handle,
                              vector_b_path=artifact.handle, pixel_size_m=.3)
    assert calculable["error"]["code"] == "E-16"
    world = await invoke(c, "vec_intersect", vector_a_path="@in.osm.image_path", vector_b_path="@in.osm.image_path")
    assert world["error"]["code"] == "E-16"


@pytest.mark.anyio
async def test_q005_inferred_pixel_gsd_disallows_null_and_malformed_vector(post_case):
    c = post_case
    c.state.profile = "base"  # Exercise fixed DORA output validation independently of P2/P6.
    await invoke(c, "seg_building_damage_opt_sar", **SEG)
    vector = await invoke(c, "ras_vectorize", mask_path="@s0.mask_path", classes=[3], pixel_size_m=.3)
    assert vector["status"] == "ok"
    original = c.bridge.call
    async def forged(*args, **kwargs):
        result = await original(*args, **kwargs)
        if args[0] == "vec.intersect":
            result.parsed["intersection_area_m2"] = None
        else:
            Path(result.parsed["buffer_path"]).write_text('{"type":"Feature","geometry":null}', encoding="utf-8")
        return result
    c.bridge.call = forged
    inter = await invoke(c, "vec_intersect", vector_a_path="@s1.vector_path", vector_b_path="@s1.vector_path")
    assert inter["error"]["code"] == "E-16"
    invalid = await invoke(c, "vec_buffer", vector_path="@s1.vector_path", meter=1.)
    assert invalid["error"]["code"] == "E-16"


@pytest.mark.anyio
async def test_tool_note_priority_and_no_vacuous_empty_input(post_case):
    from ddagent.schemas.tool_contracts import EmptyNote

    c = post_case
    # A tool-level pattern wins even though a global substring says missing.
    c.contracts.global_empty_notes.insert(0, EmptyNote(pattern="Empty input", semantics="missing_input"))
    original = c.bridge.call
    async def zero(*args, **kwargs):
        result = await original(*args, **kwargs)
        if args[0].startswith("seg."):
            with rasterio.open(result.parsed["mask_path"], "r+") as dst:
                dst.write(np.zeros((64, 64), dtype="uint8"), 1)
        if args[0] == "calc.div":
            result.parsed["note"] = "invented empty"
        return result
    c.bridge.call = zero
    await invoke(c)
    await invoke(c, "ras_vectorize", mask_path="@s0.mask_path", classes=[3])
    assert (await invoke(c, "vec_buffer", vector_path="@s1.vector_path", meter=1.))["status"] == "ok"
    c.contracts.tools["calc.div"].empty_notes = [EmptyNote(pattern="invented empty", semantics="empty_input")]
    assert (await invoke(c, "calc_div", a=1, b=2))["error"]["code"] == "E-14"


@pytest.mark.anyio
async def test_mtime_tolerance_gsd_header_fallback_and_no_input_grid_for_osm(post_case):
    c = post_case
    for record in c.store.inputs[c.state.session]:
        record.declared.pixel_size_m = None
    original = c.bridge.call
    async def slightly_old(*args, **kwargs):
        result = await original(*args, **kwargs)
        if args[0].startswith("seg."):
            os.utime(result.parsed["mask_path"], (time.time() - 1, time.time() - 1))
        return result
    c.bridge.call = slightly_old
    assert (await invoke(c))["status"] == "ok"
    artifact = c.store.artifacts[c.state.session]["@s0.mask_path"]
    assert artifact.gsd_m == .3 and artifact.gsd_source.endswith(".file.transform")
    assert (await invoke(c, "vec_buffer", vector_path="@in.osm.image_path", meter=1.))["status"] == "ok"
    assert c.store.artifacts[c.state.session]["@s1.buffer_path"].grid_source is None


@pytest.mark.anyio
async def test_empty_vector_file_cannot_contradict_reported_feature_count(post_case):
    c = post_case
    await invoke(c)
    original = c.bridge.call
    async def forged(*args, **kwargs):
        result = await original(*args, **kwargs)
        Path(result.parsed["vector_path"]).write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
        assert result.parsed["count"] > 0
        return result
    c.bridge.call = forged
    result = await invoke(c, "ras_vectorize", mask_path="@s0.mask_path", classes=[3], pixel_size_m=.3)
    assert result["error"]["code"] == "E-16"


@pytest.mark.anyio
async def test_q005_mixed_polygon_multipolygon_matches_fixed_normalization(gateway_case):
    c = gateway_case
    def square(x):
        return [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]]
    path = c.paths.data_public / "images/osm.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": square(0)}},
        {"type": "Feature", "properties": {}, "geometry": {
            "type": "MultiPolygon", "coordinates": [square(2), square(4)]}}]}), encoding="utf-8")
    state, _ = await c.store.create(NewSession(run_id="mixed", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        result = await c.executor.handle_call("vec_intersect", {"session": state.session,
            "vector_a_path": "@in.osm.image_path", "vector_b_path": "@in.osm.image_path"})
        assert result["status"] == "ok"
        assert result["result"]["intersection_count"] == 3 and result["result"]["intersection_area_m2"] is None
        assert c.store.artifacts[state.session]["@s0.intersection_path"].feature_count == 3
    finally:
        await c.bridge.stop()
