"""Actual installed SDK + synthetic subprocesses; no GPU/network/DORA import."""

import asyncio
import json
import sys
import threading
from pathlib import Path

import anyio
import psutil
import pytest
from mcp import StdioServerParameters
from mcp.types import CallToolResult, TextContent

from ddagent.data.roots import build_public_root
from ddagent.dora_bridge.stdio_bridge import StdioBridge, parse_result

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "tests/helpers/fake_dora_server.py"


@pytest.fixture
def make_bridge(tmp_path, mini_data):
    public = tmp_path / "public"
    build_public_root(mini_data, public)
    bridges = []
    def make(mode="persistent", servers=("perception", "analysis", "calculate"), extra=()):
        def command(server, root, env):
            return StdioServerParameters(command=sys.executable,
                args=["-B", str(SERVER), "--temp_dir", str(root), "--bridge-tools", *extra], env=env)
        bridge = StdioBridge(tmp_path / f"tmp_{len(bridges)}", public, REPO / "configs/tool_contracts.json",
                             mode=mode, servers=servers, command_factory=command,
                             startup_timeout_s=5, shutdown_timeout_s=0.3)
        bridges.append(bridge)
        return bridge
    return make


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["persistent", "per_call"])
async def test_modes_sessions_pid_cold_and_cleanup(make_bridge, mode):
    bridge = make_bridge(mode)
    await bridge.start()
    pids, files = [], []
    try:
        for i, tool in enumerate(["seg.building_damage"] * 2 + ["seg.building_damage_opt_sar", "seg.building_damage"]):
            async with bridge.locked():
                async with bridge.service(tool) as pid:
                    result = await bridge.call(tool, {"pre_image_path": "x", "post_image_path": "y"}, f"s{i}", 2)
                    assert result.transport_error is None
                    assert result.pid == pid and psutil.pid_exists(pid)
                    assert result.cold_start == (mode == "per_call" or i != 1)
                    assert json.loads(result.raw_text) == result.parsed
                    path = Path(result.parsed["path"])
                    assert path.parent == bridge.temp_root / f"s{i}"
                    assert (bridge.temp_root / ".session").read_text() == f"s{i}"
                    path.rename(path.with_suffix(".closed"))
                    files.append(path.with_suffix(".closed"))
                    pids.append(pid)
            if mode == "per_call":
                assert not psutil.pid_exists(pid)
        assert (len(set(pids)) == 1) == (mode == "persistent")
    finally:
        all_pids = list(bridge.pids().values()) + pids
        await bridge.stop()
        await bridge.stop()
    assert not any(bridge.alive().values())
    assert all(not psutil.pid_exists(pid) for pid in all_pids if pid)
    assert all(path.read_bytes() == b"synthetic MCP fixture\n" for path in files)


@pytest.mark.anyio
async def test_lock_owner_and_serial_boundary(make_bridge):
    bridge = make_bridge(servers=("calculate",))
    await bridge.start()
    try:
        with pytest.raises(AssertionError, match="current calling task"):
            await bridge.call("calc.div", {"a": 1, "b": 2}, "s", 1)
        async with bridge.locked():
            async def intruder():
                with pytest.raises(AssertionError):
                    await bridge.call("calc.div", {"a": 1, "b": 2}, "evil", 1)
            await asyncio.create_task(intruder())
            assert not (bridge.temp_root / ".session").exists()
        observed = []
        async def client(name):
            async with bridge.locked():
                await bridge.call("calc.div", {"a": 1, "b": 2}, name, 1)
                await anyio.sleep(.02)  # Caller moves artifacts before release.
                observed.append((bridge.temp_root / ".session").read_text())
        await asyncio.gather(client("a"), client("b"))
        assert observed == ["a", "b"]
    finally:
        await bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["persistent", "per_call"])
async def test_timeout_crash_recover_only_failed_service(make_bridge, mode):
    bridge = make_bridge(mode)
    await bridge.start()
    try:
        other = bridge.pids()["analysis"]
        for a, b, expected in [(-1, 10, "timed out"), (-2, 1, "Connection closed")]:
            async with bridge.locked():
                failed = await bridge.call("calc.div", {"a": a, "b": b}, "bad", .1)
                assert expected in failed.transport_error
                assert failed.parsed is None and not psutil.pid_exists(failed.pid)
                recovered = await bridge.call("calc.div", {"a": 1, "b": 2}, "ok", 2)
                assert recovered.transport_error is None and recovered.parsed["ratio"] == .5
            assert bridge.pids()["analysis"] == other
    finally:
        await bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("inside", [True, False])
async def test_alias_and_bad_leaf_before_session_write(make_bridge, directory_alias, inside):
    bridge = make_bridge(servers=("perception",))
    await bridge.start()
    victim = bridge.temp_root / "victim" if inside else bridge.temp_root.parent / "outside"
    victim.mkdir()
    file = victim / "echo.txt"
    file.write_bytes(b"sentinel")
    before = file.read_bytes(), file.stat().st_mtime_ns
    session_file = bridge.temp_root / ".session"
    session_file.write_text("victim", encoding="utf-8")
    session_before = session_file.read_bytes(), session_file.stat().st_mtime_ns
    directory_alias(bridge.temp_root / "alias", victim)
    try:
        async with bridge.locked():
            for name in ("alias", "../evil", "CON", "x.", ""):
                with pytest.raises(ValueError):
                    await bridge.call("seg.building_damage", {}, name, 1)
                assert (session_file.read_bytes(), session_file.stat().st_mtime_ns) == session_before
            session_file.unlink()
            directory_alias(session_file, victim)
            with pytest.raises(ValueError, match="session"):
                await bridge.call("seg.building_damage", {}, "normal", 1)
        assert (file.read_bytes(), file.stat().st_mtime_ns) == before
        assert list(victim.iterdir()) == [file]
    finally:
        await bridge.stop()


@pytest.mark.anyio
async def test_raw_text_cancellation_and_stop_from_other_task(make_bridge):
    bridge = make_bridge(servers=("calculate",))
    await asyncio.create_task(bridge.start())
    pids = list(bridge.pids().values())
    async def long_call():
        async with bridge.locked():
            return await bridge.call("calc.div", {"a": -1, "b": 10}, "s", 20)
    task = asyncio.create_task(long_call())
    await anyio.sleep(.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert all(not psutil.pid_exists(pid) for pid in pids)
    async with bridge.locked():
        assert (await bridge.call("calc.div", {"a": 1, "b": 2}, "s2", 2)).transport_error is None
    task = asyncio.create_task(long_call())
    await anyio.sleep(.1)
    await asyncio.create_task(bridge.stop())
    assert (await task).transport_error
    assert not any(bridge.alive().values())


@pytest.mark.anyio
async def test_unparsed_and_tool_error_not_transport(make_bridge):
    bridge = make_bridge(servers=("calculate",))
    await bridge.start()
    try:
        async with bridge.locked():
            result = await bridge.call("ras.area", {"mask_path": "x"}, "s", 2)
            assert result.parsed is None and result.raw_text == "deliberately not JSON"
            assert result.transport_error is None
            result = await bridge.call("calc.div", {"wrong": 1}, "s2", 2)
            assert result.transport_error is None and result.raw_text
    finally:
        await bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("extra", [("--no-initialize",), ("--ignore-eof",)])
async def test_initialization_failure_and_stubborn_shutdown(make_bridge, extra, monkeypatch):
    import ddagent.dora_bridge.stdio_bridge as module
    spawn = module._create_platform_compatible_process
    created = []
    async def record_process(**kwargs):
        if sys.platform == "win32" and "--ignore-eof" in extra:
            from mcp.os.win32.utilities import _create_windows_fallback_process
            process = await _create_windows_fallback_process(**kwargs)
        else:
            process = await spawn(**kwargs)
        created.append(process.pid)
        return process
    monkeypatch.setattr(module, "_create_platform_compatible_process", record_process)
    bridge = make_bridge(servers=("calculate",), extra=extra)
    bridge.startup_timeout_s = .15 if "--no-initialize" in extra else 5
    if "--no-initialize" in extra:
        with pytest.raises(TimeoutError):
            await bridge.start()
    else:
        await bridge.start()
    pids = list(bridge.pids().values())
    with anyio.fail_after(5):
        await bridge.stop()
    assert not any(bridge.alive().values())
    assert all(not psutil.pid_exists(pid) for pid in pids if pid)
    assert created and all(not psutil.pid_exists(pid) for pid in created)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["persistent", "per_call"])
async def test_sampler_actual_target_pid_and_per_call_lifetime(make_bridge, mode, monkeypatch):
    from ddagent.gateway.monitor import ResourceSampler
    monkeypatch.setitem(sys.modules, "pynvml", None)
    bridge = make_bridge(mode, servers=("calculate",))
    await bridge.start()
    try:
        async with bridge.locked():
            async with bridge.service("calc.div") as pid:
                with ResourceSampler(0, pid) as sampler:
                    result = await bridge.call("calc.div", {"a": 1, "b": 2}, "s", 2)
                assert sampler.pid == result.pid == pid
                assert sampler.peak_rss_mb > 0 and sampler.peak_vram_mb is None
                assert psutil.pid_exists(pid) and not sampler._thread.is_alive()
            if mode == "per_call":
                assert not psutil.pid_exists(pid)
    finally:
        await bridge.stop()


@pytest.mark.anyio
async def test_cancel_during_initialization_reaps_child(make_bridge, monkeypatch):
    import ddagent.dora_bridge.stdio_bridge as module
    spawn = module._create_platform_compatible_process
    created = []
    async def record_process(**kwargs):
        process = await spawn(**kwargs)
        created.append(process.pid)
        return process
    monkeypatch.setattr(module, "_create_platform_compatible_process", record_process)
    bridge = make_bridge(servers=("calculate",), extra=("--no-initialize",))
    task = asyncio.create_task(bridge.start())
    with anyio.fail_after(5):
        while not created:
            await anyio.sleep(.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await bridge.stop()
    assert all(not psutil.pid_exists(pid) for pid in created)


@pytest.mark.anyio
async def test_step_cancels_stalled_handshake_without_waiting_for_startup_or_grace(make_bridge, monkeypatch):
    import ddagent.dora_bridge.stdio_bridge as module

    bridge = make_bridge(mode="per_call", servers=("perception",), extra=("--no-initialize",))
    bridge.startup_timeout_s = 60
    bridge.shutdown_timeout_s = 5
    await bridge.start()
    created = []
    spawn = module._create_platform_compatible_process

    async def record_process(**kwargs):
        process = await spawn(**kwargs)
        created.append(process.pid)
        return process

    monkeypatch.setattr(module, "_create_platform_compatible_process", record_process)
    try:
        async with bridge.locked():
            started = anyio.current_time()
            with pytest.raises(TimeoutError), anyio.fail_after(1):
                async with bridge.service("seg.building_damage"):
                    pytest.fail("uninitialized service became available")
            assert anyio.current_time() - started < 3
            assert len(created) == 1 and not psutil.pid_exists(created[0])
    finally:
        await bridge.stop()


@pytest.mark.anyio
async def test_restart_after_forced_perception_exit_is_cold(make_bridge):
    bridge = make_bridge(servers=("perception",))
    await bridge.start()
    try:
        for session in ("before", "after"):
            async with bridge.locked():
                async with bridge.service("seg.building_damage") as pid:
                    result = await bridge.call("seg.building_damage",
                        {"pre_image_path": "x", "post_image_path": "y"}, session, 2)
            assert result.transport_error is None and result.cold_start and result.pid == pid
            if session == "before":
                first = psutil.Process(pid)
                first.kill()
                with anyio.fail_after(5):
                    while bridge.alive()["perception"]:
                        await anyio.sleep(.01)
            else:
                assert pid != first.pid and not first.is_running()
    finally:
        await bridge.stop()


@pytest.mark.anyio
async def test_blocked_public_root_verification_can_expire_before_spawning(make_bridge, monkeypatch):
    import ddagent.dora_bridge.stdio_bridge as module

    bridge = make_bridge(servers=("perception",))
    verifying, release = threading.Event(), threading.Event()

    def slow_verification(root):
        verifying.set()
        release.wait(5)

    monkeypatch.setattr(module, "verify_public_root", slow_verification)
    try:
        started = anyio.current_time()
        with pytest.raises(TimeoutError), anyio.fail_after(.4):
            await bridge.start()
        assert anyio.current_time() - started < 2 and verifying.is_set()
        assert bridge.pids() == {"perception": None}
        assert bridge.service_states() == {"perception": "stopped"}
        verifying.clear()
        starting = asyncio.create_task(bridge.start())
        with anyio.fail_after(2):
            while not verifying.is_set():
                await anyio.sleep(.01)
            await bridge.stop()
            with pytest.raises(ConnectionError, match="stopped during startup"):
                await starting
        assert bridge.pids() == {"perception": None}
    finally:
        release.set()
        await bridge.stop()


def test_structured_priority_and_first_text():
    result = CallToolResult(content=[TextContent(type="text", text='{"wrong": 1}')], structuredContent={"ok": 2})
    assert parse_result(result) == ({"ok": 2}, '{"wrong": 1}')
    assert parse_result(CallToolResult(content=[TextContent(type="text", text="bad"),
        TextContent(type="text", text='{"later": 1}')])) == (None, "bad")
    wrapper = CallToolResult(content=[TextContent(type="text", text='{"wrong": 1}')],
                             structuredContent={"result": '{"tool":"calc.div","ratio":0.5}'})
    assert parse_result(wrapper) == ({"tool": "calc.div", "ratio": .5}, '{"wrong": 1}')
    for structured in ({"result": "bad"}, {"result": "[1]"}, {"result": "{}", "extra": 1}):
        wrapper.structuredContent = structured
        assert parse_result(wrapper)[0] == structured
