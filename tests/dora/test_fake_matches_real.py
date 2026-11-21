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
