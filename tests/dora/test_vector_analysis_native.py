"""Pinned function bodies, real CPU envelopes and actual analysis stdio."""

import ast
import copy
import json
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.dora_bridge.stdio_bridge import StdioBridge
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession
from tests.dora.test_fake_matches_real import FIXTURES, real_function
from tests.dora.test_fake_matches_real import real_cpu as real_cpu
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.spatial_stats_v2 import segment, vectorize
from tests.helpers.vector_analysis_v2 import setup

pytestmark = [pytest.mark.dora, pytest.mark.anyio]


def test_complete_vector_function_bodies_match_fixed_dora():
    source = ast.parse((ROOT / "third_party/DORA/dora/tools/analysis.py").read_text(encoding="utf-8"))
    ours = ast.parse((ROOT / "src/ddagent/dora_bridge/dora_compat.py").read_text(encoding="utf-8"))
    names = {"vec_centroid", "vec_centroid_tool", "vec_filter_by_area", "vec_clip"}
    copies = {node.name: node for node in ours.body if isinstance(node, ast.FunctionDef) and node.name in names}
    assert set(copies) == names
    for node in source.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            original, copied = copy.deepcopy(node), copy.deepcopy(copies[node.name])
            original.decorator_list = copied.decorator_list = []
            assert ast.dump(original) == ast.dump(copied)


@pytest.mark.parametrize("mode", ["centroid", "filter_by_area", "clip"])
@pytest.mark.parametrize("empty", [False, True])
async def test_fixed_cpu_envelopes_and_files(real_cpu, tmp_path, mode, empty):
    _, analysis = real_cpu
    vector = tmp_path / "source.geojson"
    data = json.loads((FIXTURES / "osm_hospitals.geojson").read_text(encoding="utf-8"))
    if empty:
        data["features"] = []
    vector.write_text(json.dumps(data), encoding="utf-8")
    args = {"vector_path": str(vector)}
    if mode == "filter_by_area":
        args.update(min_area_m2=0, pixel_size_m=.3)
    elif mode == "clip":
        args["roi_vector_path"] = str(vector)
    else:
        args["raster_path"] = str(FIXTURES / "rasters/pre_opt.tif")
    function = {"centroid": analysis.vec_centroid_tool, "filter_by_area": analysis.vec_filter_by_area,
                "clip": analysis.vec_clip}[mode]
    expected = real_function(function)(**args)
    if isinstance(expected, str):
        expected = json.loads(expected)
    bridge = FakeBridge(tmp_path / "fake")
    await bridge.start()
    try:
        actual = (await bridge.call("vec." + mode, args, "synthetic", 20)).parsed
        for key in ("vector_path", "clip_path"):
            if key in expected and expected[key] not in (None, str(vector)):
                assert Path(actual[key]).name == Path(expected[key]).name
                assert json.loads(Path(actual[key]).read_text(encoding="utf-8")) == json.loads(
                    Path(expected[key]).read_text(encoding="utf-8"))
                actual[key] = expected[key]
        assert actual == expected
    finally:
        await bridge.stop()


async def test_real_analysis_stdio_persists_all_three_tools(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="native-vector", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        vector = await vectorize(c, state, await segment(c, state))
    finally:
        await c.bridge.stop()
    def command(server, root, env):
        return StdioServerParameters(command=sys.executable,
            args=["-B", "-m", f"dora.tools.{server}", "--temp_dir", str(root)],
            env={**env, "PYTHONPATH": str(ROOT / "third_party/DORA")})
    bridge = StdioBridge(c.paths.bridge_tmp, c.paths.data_public, c.contracts,
                         servers=("analysis",), command_factory=command)
    executor = Executor(c.config, c.contracts, c.store, bridge)
    await bridge.start()
    try:
        for alias, args in [
            ("vec_centroid", {"vector_path": vector, "raster_path": "@in.pre_image.image_path"}),
            ("vec_filter_by_area", {"vector_path": vector, "min_area_m2": 0, "pixel_size_m": .3}),
            ("vec_clip", {"vector_path": vector, "roi_vector_path": vector}),
        ]:
            result = await executor.handle_call(alias, {"session": state.session, **args})
            assert result["status"] == "ok", result
        assert all(call.executed and call.status == "SUCCEEDED" for call in c.store.calls[state.session])
        await c.store.close(state.session, "done")
        assert (c.store.directory(state) / "replay_record.json").is_file()
    finally:
        await bridge.stop()
    assert bridge.pids() == {"analysis": None}
