"""Exact fixed-source coordinate computations and unmodified analysis stdio."""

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
from tests.helpers.coordinate_v2 import setup
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.spatial_stats_v2 import segment

pytestmark = [pytest.mark.dora, pytest.mark.anyio]


@pytest.mark.parametrize("filename,row,col", [("pre_opt.tif", 0, 63), ("mask_0123.tif", 63, 0),
    ("mask_zero.tif", 0, 0), ("mask_0123.png", 10, 12), ("pre_opt.tif", -1, 0), ("pre_opt.tif", 64, 0)])
@pytest.mark.parametrize("name", ["ras.sample_point", "vec.pixel_to_world"])
async def test_exact_native_coordinate_envelopes(real_cpu, tmp_path, filename, row, col, name):
    _, analysis = real_cpu
    path = str(FIXTURES / "rasters" / filename)
    function, args = ((analysis.ras_sample_point_tool, {"image_path": path, "row": row, "col": col})
                      if name == "ras.sample_point" else
                      (analysis.vec_pixel_to_world, {"raster_path": path, "pixel_row": row, "pixel_col": col}))
    expected = json.loads(real_function(function)(**args))
    bridge = FakeBridge(tmp_path / "fake")
    await bridge.start()
    try:
        actual = await bridge.call(name, args, "synthetic", 20)
        assert actual.transport_error is None and actual.parsed == expected
    finally:
        await bridge.stop()


def test_complete_coordinate_function_bodies_match_pinned_source():
    source = ast.parse((ROOT / "third_party/DORA/dora/tools/analysis.py").read_text(encoding="utf-8"))
    ours = ast.parse((ROOT / "src/ddagent/dora_bridge/dora_compat.py").read_text(encoding="utf-8"))
    names = {"ras_sample_point", "ras_sample_point_tool", "vec_pixel_to_world"}
    copies = {n.name: n for n in ours.body if isinstance(n, ast.FunctionDef) and n.name in names}
    assert copies.keys() == names
    for node in source.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            original, copied = copy.deepcopy(node), copy.deepcopy(copies[node.name])
            original.decorator_list = copied.decorator_list = []
            assert ast.dump(original) == ast.dump(copied)


async def test_native_stdio_coordinates_persist_original_and_mask_provenance(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="native-coordinate", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        mask = await segment(c, state)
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
        for path in ("@in.pre_image.image_path", mask):
            sampled = await executor.handle_call("ras_sample_point", {"session": state.session,
                "image_path": path, "row": 63, "col": 63})
            world = await executor.handle_call("vec_pixel_to_world", {"session": state.session,
                "raster_path": path, "pixel_row": 63, "pixel_col": 63})
            assert sampled["status"] == world["status"] == "ok", (sampled, world)
        assert len(c.store.calls[state.session]) == 5
        assert all(r.executed and r.status == "SUCCEEDED" for r in c.store.calls[state.session])
        assert len((c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()) == 5
    finally:
        await bridge.stop()
    assert bridge.pids() == {"analysis": None}
