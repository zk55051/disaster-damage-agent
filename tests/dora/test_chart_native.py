"""Native chart parity, exact copied AST and unmodified calculate stdio."""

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
from tests.dora.test_fake_matches_real import real_cpu as real_cpu
from tests.dora.test_fake_matches_real import real_function
from tests.helpers.chart_v2 import CASES, setup
from tests.helpers.cpu_v2 import ROOT

pytestmark = [pytest.mark.dora, pytest.mark.anyio]


@pytest.mark.parametrize("row", CASES, ids=lambda row: row["name"])
async def test_chart_exact_native_envelope(real_cpu, tmp_path, row):
    calculate, _ = real_cpu
    expected = json.loads(real_function(calculate.tool_chart_data)(**row["args"]))
    bridge = FakeBridge(tmp_path / "fake")
    await bridge.start()
    try:
        actual = await bridge.call("tool.chart_data", row["args"], "synthetic", 20)
        assert actual.transport_error is None and actual.parsed == expected
    finally:
        await bridge.stop()


def test_chart_and_three_helpers_preserve_complete_source_ast():
    source = ast.parse((ROOT / "third_party/DORA/dora/tools/calculate.py").read_text(encoding="utf-8"))
    ours = ast.parse((ROOT / "src/ddagent/dora_bridge/dora_compat.py").read_text(encoding="utf-8"))
    names = {"_nested_get", "_normalize_label", "_render_label_template", "tool_chart_data"}
    copied = {node.name: node for node in ours.body if isinstance(node, ast.FunctionDef) and node.name in names}
    assert copied.keys() == names
    for node in source.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            original = copy.deepcopy(node)
            original.decorator_list = []
            assert ast.dump(original) == ast.dump(copied[node.name])


async def test_chart_real_stdio_through_gateway_and_persistent_records(gateway_case):
    c = setup(gateway_case)
    def command(server, root, env):
        return StdioServerParameters(command=sys.executable,
            args=["-m", f"dora.tools.{server}", "--temp_dir", str(root)],
            env={**env, "PYTHONPATH": str(ROOT / "third_party/DORA")})
    bridge = StdioBridge(c.paths.bridge_tmp, c.paths.data_public, c.contracts,
                         servers=("calculate",), command_factory=command)
    executor = Executor(c.config, c.contracts, c.store, bridge)
    state, _ = await c.store.create(NewSession(run_id="native-chart", task_id="synthetic_0_task0", group="G2"))
    await bridge.start()
    try:
        for row in CASES:
            result = await executor.handle_call("tool_chart_data", {"session": state.session, **row["args"]})
            if row.get("stub"):
                assert result["status"] == "failed" and result["error"]["code"] == "E-06"
            else:
                assert result["status"] == "ok" and result["result"]["data"] == row["data"]
                assert result["result"]["value_field"] == row["args"]["value_field"]
        assert len(c.store.calls[state.session]) == len(CASES)
        assert all(call.executed for call in c.store.calls[state.session])
        assert len((c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()) == len(CASES)
    finally:
        await bridge.stop()
    assert bridge.pids() == {"calculate": None}
