"""Unmodified native scalar tools and source-command stdio; synthetic CPU only."""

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
from tests.helpers.cpu_v2 import ROOT, SCALAR_TOOLS, cases, configure

pytestmark = [pytest.mark.dora, pytest.mark.anyio]
CASES = cases()["cases"] + cases()["edge_cases"]


@pytest.mark.parametrize("row", CASES, ids=lambda row: row["tool"])
async def test_scalar_fake_matches_native_exact_envelopes(real_cpu, tmp_path, row):
    calculate, _ = real_cpu
    function = real_function(getattr(calculate, row["tool"].replace(".", "_")))
    expected = json.loads(function(**row["args"]))
    bridge = FakeBridge(tmp_path / "fake")
    await bridge.start()
    try:
        result = await bridge.call(row["tool"], row["args"], "synthetic", 20)
        assert result.transport_error is None and result.parsed == expected
    finally:
        await bridge.stop()


async def test_seven_copies_preserve_fixed_source_ast():
    native = ast.parse((ROOT / "third_party/DORA/dora/tools/calculate.py").read_text(encoding="utf-8"))
    ours = ast.parse((ROOT / "src/ddagent/dora_bridge/dora_compat.py").read_text(encoding="utf-8"))
    native_nodes = {n.name: n for n in native.body if isinstance(n, ast.FunctionDef)}
    ours_nodes = {n.name: n for n in ours.body if isinstance(n, ast.FunctionDef)}
    for name in sorted(SCALAR_TOOLS):
        function = name.replace(".", "_")
        source = copy.deepcopy(native_nodes[function])
        source.decorator_list = []
        assert ast.dump(ours_nodes[function]) == ast.dump(source)


async def test_native_calculate_bridge_through_guards_and_durable_audit(gateway_case):
    c = configure(gateway_case)
    def command(server, root, env):
        return StdioServerParameters(command=sys.executable,
            args=["-m", f"dora.tools.{server}", "--temp_dir", str(root)],
            env={**env, "PYTHONPATH": str(ROOT / "third_party/DORA")})
    bridge = StdioBridge(c.paths.bridge_tmp, c.paths.data_public, c.contracts,
                         servers=("calculate",), command_factory=command)
    executor = Executor(c.config, c.contracts, c.store, bridge)
    state, _ = await c.store.create(NewSession(run_id="native-cpu-v2", task_id="synthetic_0_task0", group="G2"))
    await bridge.start()
    try:
        for row in cases()["cases"]:
            result = await executor.handle_call(row["tool"].replace(".", "_"), {"session": state.session, **row["args"]})
            assert result["status"] == "ok" and result["result"][row["key"]] == row["value"]
        overflow = await executor.handle_call("calc_mul", {"session": state.session, "a": 1e308, "b": 1e308})
        assert overflow["status"] == "failed" and overflow["error"]["code"] == "E-16"
        records = c.store.calls[state.session]
        assert len(records) == 8 and all(r.executed for r in records)
        assert all(r.status == "SUCCEEDED" for r in records[:7]) and records[-1].status == "FAILED"
        assert state.state == "open" and not c.store.artifacts[state.session]
        assert len((c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()) == 8
    finally:
        await bridge.stop()
    assert bridge.pids() == {"calculate": None}
