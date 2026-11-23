"""Coordinate helpers preserve raster identity, guard profiles and A2 boundaries."""

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from affine import Affine
from pyproj import Transformer

from ddagent.gateway.sessions import NewSession, SessionStore
from tests.helpers.coordinate_v2 import setup
from tests.helpers.spatial_stats_v2 import segment, vectorize

pytestmark = pytest.mark.anyio


async def create(case, group="G3"):
    state, _ = await case.store.create(NewSession(run_id="coordinate", task_id="synthetic_0_task0", group=group))
    return state


async def call(case, state, name, **args):
    return await case.executor.handle_call(name, {"session": state.session, **args})


async def test_original_and_committed_mask_coordinates_survive_reload(gateway_case):
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        original = await call(c, state, "ras_sample_point", image_path="@in.pre_image.image_path", row=0, col=63)
        assert original["status"] == "ok", original
        with rasterio.open(next(r.abs_path for r in c.store.inputs[state.session] if r.handle == "@in.pre_image.image_path")) as src:
            expected = {str(i): int(v) for i, v in enumerate(src.read()[:, 0, 63], 1)}
        assert original["result"]["pixel_values"] == expected
        mask = await segment(c, state)
        sampled = await call(c, state, "ras_sample_point", image_path=mask, row=63, col=0)
        world = await call(c, state, "vec_pixel_to_world", raster_path=mask, pixel_row=63, pixel_col=0)
        assert sampled["status"] == world["status"] == "ok", (sampled, world)
        with rasterio.open(c.store.artifacts[state.session][mask].path) as src:
            expected_mask = int(src.read(1)[63, 0])
            x, y = src.transform * (0, 63)
            lon, lat = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True).transform(x, y)
        assert sampled["result"]["pixel_values"] == {"1": expected_mask}
        assert world["result"]["longitude"] == pytest.approx(lon, abs=1e-10)
        assert world["result"]["latitude"] == pytest.approx(lat, abs=1e-10)
        replay = await call(c, state, "vec_pixel_to_world", raster_path=mask, pixel_row=63, pixel_col=0)
        assert replay == world and c.store.calls[state.session][-1].status == "REPLAYED"
        await c.store.close(state.session, "done")
        restored = SessionStore(c.config, c.paths)
        restored.load()
        record = next(r for r in restored.calls[state.session] if r.tool == "vec.pixel_to_world")
        assert record.raw_output["longitude"] == world["result"]["longitude"]
        assert record.resolved_args["raster_path"] == c.store.artifacts[state.session][mask].path
        assert not record.outputs
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("name,path,row,col", [("ras_sample_point", "image_path", "row", "col"),
    ("vec_pixel_to_world", "raster_path", "pixel_row", "pixel_col")])
@pytest.mark.parametrize("bad,code", [(True, "E-01"), (1.0, "E-01"), (-1, "E-15"), (64, "E-15")])
async def test_strict_grid_indices(gateway_case, name, path, row, col, bad, code):
    c = setup(gateway_case)
    state = await create(c)
    result = await call(c, state, name, **{path: "@in.pre_image.image_path", row: bad, col: 0})
    assert result["status"] == "rejected" and result["error"]["code"] == code
    assert not c.store.calls[state.session][-1].executed


@pytest.mark.parametrize("group,status,code", [("G3", "rejected", "E-15"), ("G1", "failed", "E-06")])
async def test_sample_bounds_shadow_executes_native_stub(gateway_case, group, status, code):
    c = setup(gateway_case)
    state = await create(c, group)
    await c.bridge.start()
    try:
        result = await call(c, state, "ras_sample_point", image_path="@in.pre_image.image_path", row=64, col=0)
        assert result["status"] == status and result["error"]["code"] == code
        record = c.store.calls[state.session][-1]
        assert record.executed == (group == "G1")
        assert any(e.check == "P8" for e in record.guard_events + record.shadow_events)
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group,status,code", [("G3", "rejected", "E-04"), ("G1", "failed", "E-16")])
async def test_unreferenced_raster_can_be_sampled_but_cannot_claim_world_coordinates(gateway_case, group, status, code):
    c = setup(gateway_case)
    task = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    data = json.loads(task.read_text())
    data["input_handles"]["@in.pre_image.image_path"]["rel_path"] = "post_opt.png"
    task.write_text(json.dumps(data), encoding="utf-8")
    state = await create(c, group)
    await c.bridge.start()
    try:
        sampled = await call(c, state, "ras_sample_point", image_path="@in.pre_image.image_path", row=0, col=0)
        assert sampled["status"] == "ok"
        world = await call(c, state, "vec_pixel_to_world", raster_path="@in.pre_image.image_path", pixel_row=0, pixel_col=0)
        assert world["status"] == status and world["error"]["code"] == code
        assert c.store.calls[state.session][-1].executed == (group == "G1")
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("damage", [False, True])
async def test_coordinate_values_do_not_become_terminal_damage_statistics(gateway_case, damage):
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        path = await segment(c, state) if damage else "@in.pre_image.image_path"
        result = await call(c, state, "ras_sample_point", image_path=path, row=0, col=0)
        assert result["status"] == "ok"
        answer = await call(c, state, "task_submit_answer", answer={"area": result["result"]["pixel_values"]["1"]},
                            evidence={"area": f"@s{result['step']}.pixel_values.1"})
        assert answer["result"]["verdict"] == "rejected"
        assert any(e.check == "A2" for e in c.store.submits[state.session][-1].events)
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("mode", ["raw_path", "vector", "other_session", "missing", "changed"])
async def test_raster_source_preserves_scope_and_file_integrity(gateway_case, mode):
    c = setup(gateway_case)
    state = await create(c)
    await c.bridge.start()
    try:
        path = "@in.pre_image.image_path"
        if mode == "raw_path":
            path = next(r.abs_path for r in c.store.inputs[state.session] if r.handle == "@in.pre_image.image_path")
        elif mode == "vector":
            path = await vectorize(c, state, await segment(c, state))
        elif mode == "other_session":
            mask = await segment(c, state)
            other, _ = await c.store.create(NewSession(run_id="other", task_id="synthetic_1_task0", group="G3"))
            state, path = other, mask
        elif mode == "missing":
            Path(next(r.abs_path for r in c.store.inputs[state.session] if r.handle == "@in.pre_image.image_path")).unlink()
        elif mode == "changed":
            with Path(next(r.abs_path for r in c.store.inputs[state.session] if r.handle == "@in.pre_image.image_path")).open("ab") as stream:
                stream.write(b"changed")
        result = await call(c, state, "ras_sample_point", image_path=path, row=0, col=0)
        assert result["status"] == "rejected" and result["error"]["code"] == "E-05"
        assert not c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("field,value", [("row", True), ("col", 2), ("pixel_values", {"1": True}),
                                       ("is_inside", False)])
async def test_sample_result_must_match_real_pixel(gateway_case, monkeypatch, field, value):
    from ddagent.dora_bridge.fake_bridge import FUNCTIONS

    c = setup(gateway_case)
    state = await create(c)
    original = FUNCTIONS["ras.sample_point"]
    def corrupted(**args):
        result = json.loads(original(**args))
        result[field] = value
        return result
    monkeypatch.setitem(FUNCTIONS, "ras.sample_point", corrupted)
    await c.bridge.start()
    try:
        result = await call(c, state, "ras_sample_point", image_path="@in.pre_image.image_path", row=0, col=0)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert not c.store.calls[state.session][-1].outputs
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("field,value", [("latitude", 0), ("longitude", 181), ("crs", "unknown")])
async def test_plausible_world_fields_are_checked_against_actual_crs(gateway_case, monkeypatch, field, value):
    from ddagent.dora_bridge.fake_bridge import FUNCTIONS

    c = setup(gateway_case)
    state = await create(c)
    original = FUNCTIONS["vec.pixel_to_world"]
    def corrupted(**args):
        result = original(**args)
        if isinstance(result, str):
            result = json.loads(result)
        result[field] = value
        return result
    monkeypatch.setitem(FUNCTIONS, "vec.pixel_to_world", corrupted)
    await c.bridge.start()
    try:
        result = await call(c, state, "vec_pixel_to_world", raster_path="@in.pre_image.image_path", pixel_row=0, pixel_col=0)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
    finally:
        await c.bridge.stop()


async def test_wgs84_rotated_affine_uses_pixel_corner_and_real_zero(gateway_case):
    c = setup(gateway_case)
    path = c.paths.data_public / "images/pre_opt.tif"
    profile = {"driver": "GTiff", "height": 64, "width": 64, "count": 2, "dtype": "uint8",
               "crs": "EPSG:4326", "transform": Affine(.1, .02, 0, .03, -.1, 0)}
    with rasterio.open(path, "w", **profile) as out:
        out.write(np.zeros((2, 64, 64), dtype="uint8"))
    state = await create(c)
    await c.bridge.start()
    try:
        sampled = await call(c, state, "ras_sample_point", image_path="@in.pre_image.image_path", row=0, col=0)
        world = await call(c, state, "vec_pixel_to_world", raster_path="@in.pre_image.image_path", pixel_row=0, pixel_col=0)
        assert sampled["status"] == world["status"] == "ok"
        assert sampled["result"]["pixel_values"] == {"1": 0, "2": 0}
        assert world["result"]["latitude"] == world["result"]["longitude"] == 0
    finally:
        await c.bridge.stop()


async def test_source_changed_during_call_cannot_receive_coordinate_success(gateway_case, monkeypatch):
    from ddagent.dora_bridge.fake_bridge import FUNCTIONS

    c = setup(gateway_case)
    state = await create(c)
    original = FUNCTIONS["ras.sample_point"]
    def changed(**args):
        # Appending leaves raster values readable, while breaking the receipt SHA.
        with Path(args["image_path"]).open("ab") as stream:
            stream.write(b"changed during CPU call")
        return original(**args)
    monkeypatch.setitem(FUNCTIONS, "ras.sample_point", changed)
    await c.bridge.start()
    try:
        result = await call(c, state, "ras_sample_point", image_path="@in.pre_image.image_path", row=0, col=0)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()
