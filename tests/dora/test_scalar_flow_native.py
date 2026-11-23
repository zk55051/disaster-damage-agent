"""Explicit numeric bindings reach the unmodified calculate stdio service."""

import sys

import pytest
from mcp import StdioServerParameters

from ddagent.dora_bridge.stdio_bridge import StdioBridge
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.scalar_flow import area, setup

pytestmark = [pytest.mark.dora, pytest.mark.anyio]


async def test_native_service_consumes_bound_numbers_and_preserves_sources(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="native-scalar-flow", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        measured = await area(c, state)
    finally:
        await c.bridge.stop()
    def command(server, root, env):
        return StdioServerParameters(command=sys.executable,
            args=["-m", f"dora.tools.{server}", "--temp_dir", str(root)],
            env={**env, "PYTHONPATH": str(ROOT / "third_party/DORA")})
    bridge = StdioBridge(c.paths.bridge_tmp, c.paths.data_public, c.contracts,
                         servers=("calculate",), command_factory=command)
    executor = Executor(c.config, c.contracts, c.store, bridge)
    await bridge.start()
    try:
        volume = await executor.handle_call("calc_volume", {"session": state.session,
            "area_m2": "@s1.area_m2", "depth_m": "@public.depth"})
        assert volume["status"] == "ok" and volume["result"]["volume_m3"] == measured * 1.25
        trips = await executor.handle_call("logi_truck_trips", {"session": state.session,
            "volume_m3": "@s2.volume_m3", "capacity_m3": "@public.capacity"})
        assert trips["status"] == "ok"
        call = c.store.calls[state.session][-1]
        assert call.executed and call.resolved_args["capacity_m3"] == 4.
        assert call.bindings[0].source == "@s2.volume_m3"
        assert call.llm_raw_args["capacity_m3"] == "@public.capacity"
    finally:
        await bridge.stop()
    assert bridge.pids() == {"calculate": None}
