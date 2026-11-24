"""Actual pinned CPU outputs, including the coordinate frame of nearest links."""

import csv
import json
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters
from pyproj import Transformer

from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.dora_bridge.stdio_bridge import StdioBridge
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession
from tests.dora.test_fake_matches_real import real_cpu as real_cpu
from tests.dora.test_fake_matches_real import real_function
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.measurement_v2 import measurement_vector, setup

pytestmark = [pytest.mark.dora, pytest.mark.anyio]


def layer(path, geometries, crs=None):
    content = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": i + 7, "name": '样例,"A"'},
         "geometry": geom} for i, geom in enumerate(geometries)]}
    if crs:
        content["crs"] = {"type": "name", "properties": {"name": crs}}
    path.write_text(json.dumps(content), encoding="utf-8")
    return str(path)


def invoke(tool, **args):
    value = real_function(tool)(**args)
    return json.loads(value) if isinstance(value, str) else value


@pytest.mark.parametrize("mode", ["length", "perimeter"])
@pytest.mark.parametrize("empty", [False, True])
async def test_fake_matches_real_measurement_bytes(real_cpu, tmp_path, mode, empty):
    _, native = real_cpu
    geo = ({"type": "LineString", "coordinates": [[0, 0], [3, 4]]} if mode == "length" else
           {"type": "Polygon", "coordinates": [[[0, 0], [3, 0], [3, 4], [0, 0]]]})
    args = {"vector_path": layer(tmp_path / "input.geojson", [] if empty else [geo]), "pixel_size_m": .5}
    raw = invoke(getattr(native, "vec_" + mode), **args)
    bridge = FakeBridge(tmp_path / "bridge")
    await bridge.start()
    try:
        fake = (await bridge.call("vec." + mode, args, "measurement", 30)).parsed
        if not empty:
            actual, expected = Path(fake.pop("table_path")), Path(raw.pop("table_path"))
            assert actual.name == expected.name and actual.read_bytes() == expected.read_bytes()
        assert fake == raw
        assert raw[f"total_{mode}_m"] == (0 if empty else 2.5 if mode == "length" else 6)
    finally:
        await bridge.stop()


@pytest.mark.parametrize("mode", ["length", "perimeter"])
async def test_real_analysis_stdio_measurement_receipt(gateway_case, mode):
    case = setup(gateway_case)
    state, _ = await case.store.create(NewSession(run_id="native-measure", task_id="synthetic_0_task0", group="G3"))
    await case.bridge.start()
    try:
        vector = await measurement_vector(case, state, mode)
    finally:
        await case.bridge.stop()
    def command(server, root, env):
        return StdioServerParameters(command=sys.executable,
            args=["-B", "-m", f"dora.tools.{server}", "--temp_dir", str(root)],
            env={**env, "PYTHONPATH": str(ROOT / "third_party/DORA")})
    bridge = StdioBridge(case.paths.bridge_tmp, case.paths.data_public, case.contracts,
                         servers=("analysis",), command_factory=command)
    executor = Executor(case.config, case.contracts, case.store, bridge)
    await bridge.start()
    try:
        result = await executor.handle_call(f"vec_{mode}", {"session": state.session, "vector_path": vector})
        assert result["status"] == "ok", result
        row = case.store.artifacts[state.session][result["result"]["table_path"]]
        assert row.kind == "table" and row.size_bytes > 0
        await case.store.close(state.session, "done")
    finally:
        await bridge.stop()
    assert bridge.pids() == {"analysis": None}


def test_native_nearest_world_links_have_metric_coordinates_and_no_declared_crs(real_cpu, tmp_path):
    _, native = real_cpu
    points = [[12.2, 55], [12.201, 55]]
    a, b = [layer(tmp_path / f"{i}.geojson", [{"type": "Point", "coordinates": xy}], "EPSG:4326")
            for i, xy in enumerate(points)]
    raw = invoke(native.vec_polygon_nearest, vector_a_path=a, vector_b_path=b)
    assert raw["pair_count"] == 1 and raw["distance_px"] is None
    links = json.loads(Path(raw["links_geojson"]).read_text(encoding="utf-8"))
    assert "crs" not in links
    coordinates = links["features"][0]["geometry"]["coordinates"]
    projected = Transformer.from_crs(4326, 32633, always_xy=True)
    for xy, original in zip(coordinates, points, strict=True):
        assert xy == pytest.approx(projected.transform(*original), abs=1e-6, rel=0)
    with Path(raw["table_path"]).open(encoding="utf-8", newline="") as stream:
        row, = csv.DictReader(stream)
    assert float(row["distance_m"]) == pytest.approx(raw["distance_m"]) and row["distance_px"] == ""
