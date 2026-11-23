"""Pinned analysis functions, native envelopes, and real analysis stdio."""

import ast
import copy
import json
import sys

import pytest
from mcp import StdioServerParameters

from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.dora_bridge.stdio_bridge import StdioBridge
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession
from tests.dora.test_fake_matches_real import FIXTURES, real_function
from tests.dora.test_fake_matches_real import real_cpu as real_cpu
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.spatial_stats_v2 import CASES, segment, setup, vectorize

pytestmark = [pytest.mark.dora, pytest.mark.anyio]


@pytest.mark.parametrize("filename,classes", [("mask_0123.tif", [2, 3]), ("mask_0123.png", [3]),
    ("mask_zero.tif", [3]), ("mask_0123.tif", [99]), ("mask_0123.tif", []),
    ("mask_0123.tif", [3, 3]), ("missing.tif", [3])])
async def test_count_pixels_exact_native_envelope(real_cpu, tmp_path, filename, classes):
    _, analysis = real_cpu
    args = {"mask_path": str(FIXTURES / "rasters" / filename), "classes": classes}
    expected = json.loads(real_function(analysis.ras_count_pixels)(**args))
    bridge = FakeBridge(tmp_path / "fake")
    await bridge.start()
    try:
        actual = await bridge.call("ras.count_pixels", args, "synthetic", 20)
        assert actual.transport_error is None and actual.parsed == expected
        if filename == "mask_zero.tif":
            assert actual.parsed["total"] == actual.parsed["counts"]["3"] == 0
    finally:
        await bridge.stop()


@pytest.mark.parametrize("row", CASES, ids=lambda row: row["name"])
async def test_max_polygon_exact_native_envelope(real_cpu, tmp_path, row):
    _, analysis = real_cpu
    path = tmp_path / "fabricated.geojson"
    if row["vector"] is not None:
        path.write_text(json.dumps(row["vector"]) + "\n", encoding="utf-8")
    args = {"vector_path": str(path), **row["args"]}
    expected = json.loads(real_function(analysis.vec_max_polygon)(**args))
    bridge = FakeBridge(tmp_path / "fake")
    await bridge.start()
    try:
        actual = await bridge.call("vec.max_polygon", args, "synthetic", 20)
        assert actual.transport_error is None and actual.parsed == expected
        if row.get("stub"):
            assert expected["status"] == "stub"
        else:
            assert expected["max_area_m2"] == pytest.approx(row["max_area_m2"])
            assert expected["max_pixel_count"] == row["max_pixel_count"]
            assert expected["total_polygons"] == row["total_polygons"]
            assert len(expected["topk_polygons"]) == row["selected"]
    finally:
        await bridge.stop()


def test_spatial_stat_copies_preserve_complete_function_asts():
    source = ast.parse((ROOT / "third_party/DORA/dora/tools/analysis.py").read_text(encoding="utf-8"))
    ours = ast.parse((ROOT / "src/ddagent/dora_bridge/dora_compat.py").read_text(encoding="utf-8"))
    names = {"ras_count_pixels", "vec_max_polygon"}
    copied = {node.name: node for node in ours.body if isinstance(node, ast.FunctionDef) and node.name in names}
    assert copied.keys() == names
    for node in source.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            original, new = copy.deepcopy(node), copy.deepcopy(copied[node.name])
            original.decorator_list = new.decorator_list = []
            assert ast.dump(original) == ast.dump(new)


async def test_real_analysis_stdio_uses_committed_synthetic_damage_receipts(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="native-spatial", task_id="synthetic_0_task0", group="G3"))
    # Perception and vector generation remain synthetic. Only the two new CPU
    # analysis calls below run in the unmodified native service.
    await c.bridge.start()
    try:
        mask = await segment(c, state)
        vector = await vectorize(c, state, mask)
    finally:
        await c.bridge.stop()

    def command(server, root, env):
        return StdioServerParameters(command=sys.executable,
            args=["-m", f"dora.tools.{server}", "--temp_dir", str(root)],
            env={**env, "PYTHONPATH": str(ROOT / "third_party/DORA")})

    bridge = StdioBridge(c.paths.bridge_tmp, c.paths.data_public, c.contracts,
                         servers=("analysis",), command_factory=command)
    executor = Executor(c.config, c.contracts, c.store, bridge)
    await bridge.start()
    try:
        counted = await executor.handle_call("ras_count_pixels", {"session": state.session, "mask_path": mask, "classes": [3]})
        analysis_pid = bridge.pids()["analysis"]
        maximum = await executor.handle_call("vec_max_polygon", {"session": state.session, "vector_path": vector})
        assert counted["status"] == maximum["status"] == "ok", (counted, maximum)
        assert counted["result"]["total"] > 0 and maximum["result"]["max_area_m2"] > 0
        assert analysis_pid is not None and bridge.pids()["analysis"] == analysis_pid
        assert [call.tool for call in c.store.calls[state.session][2:]] == ["ras.count_pixels", "vec.max_polygon"]
        assert all(call.executed for call in c.store.calls[state.session])
        assert len((c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()) == 4
    finally:
        await bridge.stop()
    assert bridge.pids() == {"analysis": None}
