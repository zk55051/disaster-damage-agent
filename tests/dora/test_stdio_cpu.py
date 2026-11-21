"""Production command path with fixed DORA CPU tools and synthetic data only."""

import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from ddagent.data.roots import build_public_root
from ddagent.dora_bridge.stdio_bridge import StdioBridge

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.dora
@pytest.mark.anyio
async def test_real_calculate_stdio_native_envelope(mini_data, tmp_path):
    public = tmp_path / "public"
    build_public_root(mini_data, public)
    def source_command(server, root, env):
        return StdioServerParameters(command=sys.executable,
            args=["-m", f"dora.tools.{server}", "--temp_dir", str(root)],
            env={**env, "PYTHONPATH": str(REPO / "third_party/DORA")})
    bridge = StdioBridge(tmp_path / "tmp", public, REPO / "configs/tool_contracts.json",
                         servers=("calculate",), command_factory=source_command)
    await bridge.start()
    try:
        async with bridge.locked():
            result = await bridge.call("calc.div", {"a": 1, "b": 2}, "synthetic", 20)
        assert result.transport_error is None
        assert result.parsed == {"tool": "calc.div", "a": 1.0, "b": 2.0, "ratio": .5}
    finally:
        await bridge.stop()
