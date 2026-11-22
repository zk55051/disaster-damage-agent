"""Real CPU functions from pinned DORA; never import perception or torch."""

import importlib
import inspect
import json
import sys
from pathlib import Path

import pytest

from ddagent.dora_bridge.fake_bridge import FakeBridge

pytestmark = [pytest.mark.dora, pytest.mark.anyio]
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture(scope="module")
def real_cpu(tmp_path_factory):
    root = tmp_path_factory.mktemp("real_cpu")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(root)
        patch.setattr(sys, "argv", ["x", "--temp_dir", str(root / "t")])
        calculate = importlib.import_module("dora.tools.calculate")
        analysis = importlib.import_module("dora.tools.analysis")
    assert callable(real_function(calculate.ras_area)) and callable(real_function(analysis.ras_vectorize))
    assert "dora.tools.perception" not in sys.modules and "torch" not in sys.modules
    return calculate, analysis


def real_function(tool):
    # fastmcp 3.2.3 settings.py L366–383 defaults to function mode;
    # local_provider/decorators/tools.py L356–402 supports both returns.
    from fastmcp.tools import FunctionTool

    fn = tool.fn if isinstance(tool, FunctionTool) else tool
    assert inspect.isfunction(fn) and fn.__module__.startswith("dora.tools.")
    return fn


def equivalent(fake, real):
    assert fake.keys() == real.keys()
    for key in real:
        if key.endswith("_path") and real[key] is not None:
            assert Path(fake[key]).name == Path(real[key]).name
            if key not in {"mask_path", "vector_a_path", "vector_b_path"}:
                assert Path(fake[key]).is_file() == Path(real[key]).is_file()
        elif isinstance(real[key], (int, float)):
            assert fake[key] == pytest.approx(real[key], rel=1e-6, abs=1e-12)
        elif key == "error":
            assert isinstance(fake[key], str) and fake[key]
        else:
            assert fake[key] == real[key]


@pytest.mark.parametrize("filename,classes,gsd", [("mask_0123.tif", [3], 0.3), ("mask_0123.png", [2, 3], 0.3),
    ("mask_zero.tif", [3], 0.3), ("mask_0123.png", [], -0.3), ("mask_bad_values.tif", None, 0)])
async def test_area_keys_and_values(real_cpu, tmp_path, filename, classes, gsd):
    calculate, _ = real_cpu
    args = {"mask_path": str(FIXTURES / "rasters" / filename), "classes": classes, "pixel_size_m": gsd}
    real = json.loads(real_function(calculate.ras_area)(**args))
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    try:
        fake = await bridge.call("ras.area", args, "a", 20)
        assert fake.transport_error is None
        equivalent(fake.parsed, real)
    finally:
        await bridge.stop()


@pytest.mark.parametrize("filename,classes,gsd", [("mask_0123.tif", [2, 3], 0.3), ("mask_0123.tif", [3], None),
    ("mask_0123.png", [3], None), ("mask_0123.png", [3], 0), ("mask_0123.png", [2], 0.3),
    ("mask_zero.tif", [3], 0.3), ("mask_0123.tif", [], 0.3), ("missing.tif", [3], None)])
async def test_vectorize_count_area_and_filename(real_cpu, tmp_path, filename, classes, gsd):
    _, analysis = real_cpu
    args = {"mask_path": str(FIXTURES / "rasters" / filename), "classes": classes, "pixel_size_m": gsd}
    real = json.loads(real_function(analysis.ras_vectorize)(**args))
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    try:
        fake = await bridge.call("ras.vectorize", args, "a", 20)
        equivalent(fake.parsed, real)
        if real["vector_path"]:
            # CRS, geometry, properties and nulls must match, not just counts.
            import geopandas as gpd
            from geopandas.testing import assert_geodataframe_equal
            assert_geodataframe_equal(gpd.read_file(fake.parsed["vector_path"]), gpd.read_file(real["vector_path"]))
    finally:
        await bridge.stop()


@pytest.mark.parametrize("filename", ["osm_hospitals.geojson", "rasters/mask_0123.png", "rasters/mask_zero.tif", "missing.geojson"])
async def test_connected_vector_raster_and_missing(real_cpu, tmp_path, filename):
    _, analysis = real_cpu
    args = {"vector_path": str(FIXTURES / filename)}
    real = json.loads(real_function(analysis.vec_connected_components)(**args))
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    try:
        fake = await bridge.call("vec.connected_components", args, "a", 20)
        equivalent(fake.parsed, real)
    finally:
        await bridge.stop()


@pytest.mark.parametrize("a,b", [(7, 2), (1, 0), (-2.5, -0.3), (0, 1)])
async def test_division_including_zero_denominator(real_cpu, tmp_path, a, b):
    calculate, _ = real_cpu
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    try:
        fake = await bridge.call("calc.div", {"a": a, "b": b}, "a", 20)
        equivalent(fake.parsed, json.loads(real_function(calculate.calc_div)(a=a, b=b)))
    finally:
        await bridge.stop()


@pytest.mark.parametrize("filename", ["mask_0123.tif", "mask_0123.png", "mask_zero.tif"])
async def test_buffer_and_intersection_with_nullable_areas(real_cpu, tmp_path, filename):
    _, analysis = real_cpu
    mask = str(FIXTURES / "rasters" / filename)
    # Use exactly the same input paths for both tools so output hashes match.
    vector = json.loads(real_function(analysis.ras_vectorize)(mask, [3], None))["vector_path"]
    for meter in (0, 0.3):
        buffer_args = {"vector_path": vector, "meter": meter}
        real_buffer = json.loads(real_function(analysis.vec_buffer)(**buffer_args))
        bridge = FakeBridge(tmp_path / str(meter))
        await bridge.start()
        try:
            fake = await bridge.call("vec.buffer", buffer_args, "a", 20)
            equivalent(fake.parsed, real_buffer)
            args = {"vector_a_path": vector, "vector_b_path": real_buffer["buffer_path"], "pixel_size_m": None}
            real_inter = json.loads(real_function(analysis.vec_intersect)(**args))
            fake_inter = await bridge.call("vec.intersect", args, "a", 20)
            equivalent(fake_inter.parsed, real_inter)
        finally:
            await bridge.stop()


@pytest.mark.parametrize("filename", ["mask_0123.tif", "mask_0123.png", "mask_zero.tif"])
async def test_q005_postguard_accepts_only_actual_fixed_cpu_branches(real_cpu, tmp_path, gateway_case, filename):
    import copy
    import shutil
    import time

    from ddagent.gateway.sessions import NewSession
    from ddagent.guards.post import check_outputs
    from ddagent.hashing import sha256_file
    from ddagent.ledger.handles import HandleRegistry
    from ddagent.raster.inspect import inspect_raster

    _, analysis = real_cpu
    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="realcpu", task_id="synthetic_0_task0", group="G2"))
    mask = tmp_path / filename
    shutil.copyfile(FIXTURES / "rasters" / filename, mask)
    source = next(r for r in c.store.inputs[state.session] if r.handle == "@in.pre_image.image_path")
    source.abs_path, source.sha256, source.file = str(mask), sha256_file(mask), inspect_raster(mask)
    source.frame = "world:EPSG:32628" if source.file.crs else "pixel:" + source.handle
    registry = HandleRegistry(c.store.inputs[state.session], {})
    output_root = tmp_path / "outputs"
    output_root.mkdir()

    def guard(name, raw, args, step):
        raw = copy.deepcopy(raw)
        for key in c.contracts.tools[name].outputs:
            if raw.get(key):
                dest = output_root / Path(raw[key]).name
                if Path(raw[key]) != dest:
                    shutil.copyfile(raw[key], dest)
                raw[key] = str(dest)
        post = check_outputs(c.contracts, name, raw, session=state, step=step, args=args,
            registry=registry, source_root=output_root, started_at=time.time() - 1, mtime_tolerance_s=2)
        return post, raw

    raw = json.loads(real_function(analysis.ras_vectorize)(str(mask), [3], None))
    args = {"mask_path": source.handle, "classes": [3]}
    vector, vector_raw = guard("ras.vectorize", raw, args, 0)
    assert vector.status == "ok"
    registry.register(vector.artifacts)
    if filename == "mask_0123.png":
        assert raw["total_area_m2"] == 0  # Source L250–259: no GSD does not authorize null here.
    if raw["count"]:
        forged = copy.deepcopy(raw)
        forged["total_area_m2"] = None
        assert guard("ras.vectorize", forged, args, 9)[0].error.code == "E-16"
    else:
        assert raw["total_area_m2"] is None and vector.artifacts[0].valid_empty
        buffer = json.loads(real_function(analysis.vec_buffer)(vector_raw["vector_path"], 1.))
        assert "distance_input_m" not in buffer and buffer["buffer_path"] is None
        assert guard("vec.buffer", buffer, {"vector_path": "@s0.vector_path", "meter": 1.}, 1)[0].status == "ok"
    inter_args = {"vector_a_path": "@s0.vector_path", "vector_b_path": "@s0.vector_path"}
    real_inter = json.loads(real_function(analysis.vec_intersect)(vector_raw["vector_path"], vector_raw["vector_path"], None))
    inter, _ = guard("vec.intersect", real_inter, inter_args, 2)
    assert inter.status == "ok"
    if filename == "mask_0123.tif":
        assert real_inter["intersection_area_m2"] is not None
        real_inter["intersection_area_m2"] = None
        assert guard("vec.intersect", real_inter, inter_args, 9)[0].error.code == "E-16"
    else:
        assert real_inter["intersection_area_m2"] is None
    assert "dora.tools.perception" not in sys.modules and "torch" not in sys.modules


async def test_q005_mixed_geometry_normalization_matches_real_cpu(real_cpu, tmp_path, gateway_case):
    import shutil
    import time

    from ddagent.gateway.sessions import NewSession
    from ddagent.guards.post import check_outputs
    from ddagent.ledger.handles import HandleRegistry

    _, analysis = real_cpu
    c = gateway_case
    def square(x):
        return [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]]
    vector = c.paths.data_public / "images/osm.geojson"
    vector.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": square(0)}},
        {"type": "Feature", "properties": {}, "geometry": {
            "type": "MultiPolygon", "coordinates": [square(2), square(4)]}}]}), encoding="utf-8")
    state, _ = await c.store.create(NewSession(run_id="mixed", task_id="synthetic_0_task0", group="G2"))
    raw = json.loads(real_function(analysis.vec_intersect)(str(vector), str(vector), None))
    assert raw["intersection_count"] == 3 and raw["intersection_area_m2"] is None
    output = tmp_path / Path(raw["intersection_path"]).name
    shutil.copyfile(raw["intersection_path"], output)
    raw["intersection_path"] = str(output)
    post = check_outputs(c.contracts, "vec.intersect", raw, session=state, step=0,
        args={"vector_a_path": "@in.osm.image_path", "vector_b_path": "@in.osm.image_path"},
        registry=HandleRegistry(c.store.inputs[state.session], {}), source_root=tmp_path,
        started_at=time.time() - 1, mtime_tolerance_s=2)
    assert post.status == "ok" and post.artifacts[0].feature_count == 3
    assert "dora.tools.perception" not in sys.modules and "torch" not in sys.modules
