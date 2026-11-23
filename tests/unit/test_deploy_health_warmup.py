"""Actual FakeBridge state and startup cleanup under failure/cancellation."""

import os
from pathlib import Path
from types import SimpleNamespace

import anyio
import pytest

from ddagent.dora_bridge.stdio_bridge import StdioBridge
from ddagent.gateway.health import MIN_FREE_BYTES, snapshot
from ddagent.gateway.sessions import NewSession
from ddagent.gateway.warmup import warmup

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


def health(c, free=MIN_FREE_BYTES):
    return snapshot(c.config, c.paths, c.store, c.executor.cache, c.bridge,
                    disk_usage=lambda _: SimpleNamespace(free=free))


async def test_health_actual_cache_open_sessions_and_dead_service(gateway_case):
    c = gateway_case
    c.paths.cache_root.mkdir()
    await c.bridge.start()
    try:
        assert health(c)["ok"] and health(c)["cache"]["entries"] == 0
        # A real synthetic checkpoint receipt is required before the cache can
        # publish. No real weights or GPU model are involved.
        (c.paths.data_public / "checkpoints/seg_building_damage.safetensors").write_bytes(b"synthetic-health-checkpoint")
        s, _ = await c.store.create(NewSession(run_id="health", task_id="synthetic_0_task0", group="G2"))
        result = await c.executor.handle_call("seg_building_damage", {"session": s.session,
            "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
        assert result["status"] == "ok"
        state = health(c)
        assert state["cache"]["entries"] == 1 and state["open_sessions"] == 1
        await c.store.close(s.session, "done")
        assert health(c)["open_sessions"] == 0
        c.bridge._alive["analysis"] = False
        assert not health(c)["ok"] and health(c)["bridge"]["services"]["analysis"]["state"] == "dead"
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("free,ok", [(19_900_000_000, False), (20_000_000_000, True), (20_000_000_001, True)])
async def test_disk_boundary(gateway_case, free, ok):
    c = gateway_case
    c.paths.cache_root.mkdir()
    await c.bridge.start()
    assert health(c, free)["ok"] is ok
    await c.bridge.stop()


async def test_unknown_and_unreadable_are_unhealthy(gateway_case, monkeypatch):
    c = gateway_case
    c.paths.cache_root.mkdir()
    await c.bridge.start()
    monkeypatch.setattr(c.bridge, "alive", lambda: {"perception": True})
    assert health(c)["bridge"]["services"]["analysis"]["alive"] is None
    assert not health(c)["ok"]
    def unreadable(_):
        raise PermissionError("synthetic inaccessible disk")
    state = snapshot(c.config, c.paths, c.store, c.executor.cache, c.bridge, disk_usage=unreadable)
    assert all(d["free_bytes"] is None and d["ok"] is False for d in state["disks"].values())
    await c.bridge.stop()


async def test_stdio_per_call_has_explicit_not_started_state(gateway_case):
    c = gateway_case
    c.paths.cache_root.mkdir()
    bridge = StdioBridge(c.paths.bridge_tmp, c.paths.data_public, c.contracts, mode="per_call")
    await bridge.start()
    try:
        c.config.bridge.mode = "per_call"
        state = snapshot(c.config, c.paths, c.store, c.executor.cache, bridge,
                         disk_usage=lambda _: SimpleNamespace(free=MIN_FREE_BYTES))
        assert not state["ok"]
        assert all(v["state"] == "not_started" and v["alive"] is False
                   for v in state["bridge"]["services"].values())
    finally:
        await bridge.stop()


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("mode", ["success", "stub", "exception", "cancel"])
async def test_warmup_preserves_pointer_resources_and_releases_lock(gateway_case, monkeypatch, existing, mode):
    c = gateway_case
    c.paths.cache_root.mkdir()
    await c.bridge.start()
    pointer = c.bridge.temp_root / ".session"
    original = b"other-session\r\n\x00binary-pointer"
    before_ns = 1_700_000_000_012_345_600
    if existing:
        pointer.write_bytes(original)
        os.utime(pointer, ns=(before_ns, before_ns))
        before_ns = pointer.stat().st_mtime_ns
    other = c.bridge.temp_root / "other-session"
    other.mkdir()
    (other / "keep.txt").write_text("unchanged", encoding="utf-8")
    call = c.bridge.call
    async def invoke(tool, args, session_id, timeout_s):
        c.bridge._require_lock()
        pointer.write_text(session_id, encoding="utf-8")
        if mode == "exception":
            raise OSError("synthetic warmup failure")
        if mode == "cancel":
            await anyio.sleep_forever()
        return await call(tool, args, session_id, timeout_s)
    monkeypatch.setattr(c.bridge, "call", invoke)
    if mode == "stub":
        c.bridge.fault = {"stub": "CUDA out of memory synthetic"}
    try:
        with anyio.move_on_after(.1 if mode == "cancel" else 30) as scope:
            result = await warmup(c.bridge, ROOT / "tests/fixtures/rasters", 30)
        assert scope.cancel_called is (mode == "cancel")
        if mode != "cancel":
            assert result["status"] == ("succeeded" if mode == "success" else "failed")
        assert c.store.sessions == {} and c.executor.cache.index == {} and list(c.paths.cache_root.iterdir()) == []
        if existing:
            assert pointer.read_bytes() == original and pointer.stat().st_mtime_ns == before_ns
        else:
            assert not pointer.exists()
        assert (other / "keep.txt").read_text() == "unchanged"
        assert {p.name for p in c.bridge.temp_root.iterdir()} == ({"other-session", ".session"} if existing else {"other-session"})
        async with c.bridge.locked():
            c.bridge._require_lock()
    finally:
        await c.bridge.stop()
