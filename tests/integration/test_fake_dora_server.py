"""Launch actual stdio SDK clients and verify cleanup, session switch and exit."""

import json
import sys
from pathlib import Path

import anyio
import psutil
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError

SERVER = Path(__file__).resolve().parents[1] / "helpers/fake_dora_server.py"


def params(root):
    return StdioServerParameters(command=sys.executable, args=["-B", str(SERVER), "--temp_dir", str(root)],
                                 env={"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}, cwd=root.parent)


def parsed(result):
    assert not result.isError
    return result.structuredContent or json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_initialize_echo_session_sleep_cancel_and_clean_exit(tmp_path):
    root = tmp_path / "server"
    root.mkdir()
    files = []
    with (tmp_path / "stderr.txt").open("w", encoding="utf-8") as errors:
        async with stdio_client(params(root), errlog=errors) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert {tool.name for tool in tools.tools} == {"echo_write", "sleep", "crash"}
                for name in ("first", "second"):
                    (root / ".session").write_text(name, encoding="utf-8")
                    result = parsed(await session.call_tool("echo_write", {"filename": "file.txt"}))
                    pid = result["pid"]
                    assert psutil.pid_exists(pid)
                    path = Path(result["path"])
                    assert path == root / name / "file.txt" and path.read_bytes() == b"synthetic MCP fixture\n"
                    files.append(path)
                assert parsed(await session.call_tool("sleep", {"seconds": 0.01}))["slept"] == 0.01
                with anyio.move_on_after(0.05) as cancelled:
                    await session.call_tool("sleep", {"seconds": 10})
                assert cancelled.cancel_called
                assert parsed(await session.call_tool("echo_write"))["pid"] == pid
                (root / ".session").write_text("../escape", encoding="utf-8")
                assert (await session.call_tool("echo_write")).isError
    assert not psutil.pid_exists(pid)
    for file in files:
        file.rename(file.with_suffix(".closed"))
    assert "Failed to parse JSONRPC" not in (tmp_path / "stderr.txt").read_text(encoding="utf-8")


@pytest.mark.anyio
async def test_crash_closes_transport_and_process(tmp_path):
    root = tmp_path / "server"
    root.mkdir()
    with (tmp_path / "stderr.txt").open("w", encoding="utf-8") as errors:
        async with stdio_client(params(root), errlog=errors) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                pid = parsed(await session.call_tool("echo_write"))["pid"]
                with pytest.raises(McpError, match="Connection closed"):
                    with anyio.fail_after(5):
                        await session.call_tool("crash")
    assert not psutil.pid_exists(pid)
    assert (root / "echo.txt").read_bytes() == b"synthetic MCP fixture\n"


@pytest.mark.anyio
@pytest.mark.parametrize("inside", [True, False])
async def test_alias_refused_before_victim_write(tmp_path, directory_alias, inside):
    root = tmp_path / "root"
    root.mkdir()
    victim = root / "victim" if inside else tmp_path / "victim"
    victim.mkdir()
    artifact = victim / "echo.txt"
    artifact.write_bytes(b"victim sentinel\n")
    before = artifact.read_bytes(), artifact.stat().st_mtime_ns
    directory_alias(root / "alias", victim)
    (root / ".session").write_text("alias", encoding="utf-8")
    with (tmp_path / "stderr.txt").open("w", encoding="utf-8") as errors:
        async with stdio_client(params(root), errlog=errors) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                assert (await session.call_tool("echo_write")).isError
    assert (artifact.read_bytes(), artifact.stat().st_mtime_ns) == before
    assert list(victim.iterdir()) == [artifact]
