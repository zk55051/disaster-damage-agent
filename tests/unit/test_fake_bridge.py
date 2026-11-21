"""All eight offline tools, genuine empty envelopes and injectable failures."""

import hashlib
import json
import os
import sys
from pathlib import Path

import anyio
import pytest
import rasterio

from ddagent.dora_bridge.base import Bridge
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.hashing import sha256_file

ROOT = Path(__file__).resolve().parents[1] / "fixtures"
RASTERS = ROOT / "rasters"


async def invoke(bridge, tool, **args):
    result = await bridge.call(tool, args, "synthetic", 10)
    assert result.transport_error is None
    assert result.started_at <= result.ended_at
    assert json.loads(result.raw_text) == result.parsed
    assert result.server in {"perception", "analysis", "calculate"} and result.pid == os.getpid()
    return result.parsed


@pytest.mark.anyio
async def test_segmentation_save_rules_names_metadata_and_cold_start(tmp_path):
    bridge = FakeBridge(tmp_path)
    assert isinstance(bridge, Bridge) and not any(bridge.alive().values())
    await bridge.start()
    try:
        for tool, pre, expected in (("seg.building_damage", "pre_opt.tif", ".tif"),
                                    ("seg.building_damage", "pre_opt.png", ".png"),
                                    ("seg.building_damage_opt_sar", "pre_opt.tif", ".png")):
            args = {"pre_image_path": str(RASTERS / pre), "post_image_path": str(RASTERS / "post_opt.tif")}
            result = await bridge.call(tool, args, "a1", 10)
            assert result.cold_start == (tool.endswith("opt_sar") or pre.endswith("tif"))
            data = result.parsed
            assert set(data) == {"tool", "mask_path", "classes", "_meta"}
            assert data["classes"] == {"1": "intact", "2": "partially damaged", "3": "totally destroyed"}
            path = Path(data["mask_path"])
            base = "seg_building_damage_optsar_mask" if tool.endswith("opt_sar") else "seg_building_damage_mask"
            digest = hashlib.md5("|".join(args.values()).encode()).hexdigest()[:6]
            assert path == tmp_path / "a1" / f"{base}_{digest}{expected}"
            with rasterio.open(path) as src:
                assert src.shape == (64, 64) and src.count == 1 and src.dtypes == ("uint8",)
                assert set(src.read(1).ravel()) == {0, 1, 2, 3}
                assert (src.crs is not None) == (expected == ".tif")
            assert data["_meta"] == {"question_id": "a1", "worker_id": 0, "pid": os.getpid(), "gpu_slot": "cpu",
                                     "lock_wait_ms": 0.0, "forward_ms": 0.0}
            path.rename(path.with_name("closed_" + path.name))
        assert "dora.tools.perception" not in sys.modules and "torch" not in sys.modules
    finally:
        await bridge.stop()
    assert not any(bridge.alive().values())


@pytest.mark.anyio
async def test_deterministic_segmentation_and_mismatched_or_missing_input(tmp_path):
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    args = {"pre_image_path": str(RASTERS / "pre_opt.tif"), "post_image_path": str(RASTERS / "post_opt.tif")}
    first = await bridge.call("seg.building_damage", args, "a", 10)
    second = await bridge.call("seg.building_damage", args, "b", 10)
    assert sha256_file(first.parsed["mask_path"]) == sha256_file(second.parsed["mask_path"])
    assert Path(first.parsed["mask_path"]).parent != Path(second.parsed["mask_path"]).parent
    for post in (RASTERS / "post_opt_48.tif", tmp_path / "missing.tif"):
        result = await bridge.call("seg.building_damage", {**args, "post_image_path": str(post)}, "invalid", 10)
        assert result.parsed["status"] == "stub" and result.parsed["error"]
        assert set(result.parsed) == {"tool", "status", "note", "inputs", "error"}
        assert not list((tmp_path / "invalid").glob("*"))
    await bridge.stop()


@pytest.mark.anyio
async def test_cpu_tools_and_nullable_valid_empty_results(tmp_path):
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    mask = str(RASTERS / "mask_0123.tif")
    area = await invoke(bridge, "ras.area", mask_path=mask, classes="[3]", pixel_size_m=0.3)
    assert area == {"tool": "ras.area", "pixel_count": 336, "pixel_size_m": 0.3, "area_m2": 30.24}
    vector = await invoke(bridge, "ras.vectorize", mask_path=mask, classes=[3], pixel_size_m=0.3)
    assert set(vector) == {"tool", "vector_path", "count", "total_pixels", "total_area_m2"}
    assert vector["count"] == 2 and vector["total_pixels"] == 336
    assert Path(vector["vector_path"]).parent == tmp_path / "synthetic"
    count = await invoke(bridge, "vec.connected_components", vector_path=vector["vector_path"])
    assert count == {"tool": "vec.connected_components", "count": 2, "vector_path": vector["vector_path"], "mode": "vector"}
    buffered = await invoke(bridge, "vec.buffer", vector_path=vector["vector_path"], meter=1.0)
    assert set(buffered) == {"tool", "buffer_path", "distance_input_m", "distance_used_units", "input_vector"}
    intersection = await invoke(bridge, "vec.intersect", vector_a_path=vector["vector_path"],
                                vector_b_path=buffered["buffer_path"], pixel_size_m=0.3)
    assert intersection["intersection_count"] == 2 and intersection["intersection_area_m2"] == pytest.approx(30.24)
    assert set(intersection) == {"tool", "intersection_path", "intersection_count", "intersecting_a_count",
                                 "intersecting_b_count", "intersection_area_px2", "intersection_area_m2", "pixel_size_m"}
    assert (await invoke(bridge, "calc.div", a=4, b=0)) == {"tool": "calc.div", "ratio": 0.0, "a": 4.0, "b": 0.0}
    zero = await invoke(bridge, "ras.vectorize", mask_path=str(RASTERS / "mask_zero.tif"), classes=[3])
    assert zero["total_area_m2"] is None and zero["count"] == 0 and Path(zero["vector_path"]).is_file()
    empty_buffer = await invoke(bridge, "vec.buffer", vector_path=zero["vector_path"], meter=5)
    assert empty_buffer == {"tool": "vec.buffer", "buffer_path": None, "vector_path": zero["vector_path"],
                             "note": "Empty input; no features to buffer."}
    empty_intersection = await invoke(bridge, "vec.intersect", vector_a_path=zero["vector_path"],
                                      vector_b_path=zero["vector_path"])
    assert empty_intersection["intersection_area_m2"] is None
    assert empty_intersection["note"] == "One or both inputs are empty or have no geometry."
    assert Path(empty_intersection["intersection_path"]).is_file()
    await bridge.stop()


@pytest.mark.anyio
async def test_missing_inputs_and_raster_component_fallback(tmp_path):
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    missing = str(tmp_path / "missing")
    data = await invoke(bridge, "ras.vectorize", mask_path=missing, classes=[3])
    assert data["note"] == "No raster data available; zero features extracted." and data["vector_path"] is None
    data = await invoke(bridge, "vec.connected_components", vector_path=missing)
    assert data["note"] == "No input vector available; zero components." and data["count"] == 0
    data = await invoke(bridge, "ras.area", mask_path=missing, pixel_size_m=0.3)
    assert data["status"] == "stub" and "error" in data
    data = await invoke(bridge, "vec.buffer", vector_path=missing, meter=1)
    assert data["note"] == "Empty input; no features to buffer."
    data = await invoke(bridge, "vec.connected_components", vector_path=str(RASTERS / "mask_0123.png"))
    assert data["count"] == 4 and data["mode"] == "raster" and data["vector_error"]
    await bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("hook", ["stub", "error_key", "missing_input_note", "no_output_file", "stale_file"])
async def test_fault_hooks_have_real_file_effects(tmp_path, hook):
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    args = {"pre_image_path": str(RASTERS / "pre_opt.tif"), "post_image_path": str(RASTERS / "post_opt.tif")}
    if hook in {"stale_file", "no_output_file"}:
        seed = await bridge.call("seg.building_damage", args, "s", 10)
        path = Path(seed.parsed["mask_path"])
        os.utime(path, (1000000000, 1000000000))
        before = (path.read_bytes(), path.stat().st_mtime_ns)
    bridge.fault = {hook: "CUDA out of memory" if hook == "stub" else "synthetic error" if hook == "error_key" else True}
    result = await bridge.call("seg.building_damage", args, "s", 10)
    assert result.transport_error is None
    if hook == "stub":
        assert result.parsed["error"] == "CUDA out of memory" and result.parsed["status"] == "stub"
        assert result.parsed["inputs"] == {"error": "CUDA out of memory", **args}
    elif hook == "error_key":
        assert result.parsed["error"] == "synthetic error" and Path(result.parsed["mask_path"]).is_file()
    elif hook == "missing_input_note":
        assert result.parsed == {"tool": "seg.building_damage", "note": "No input data available; returning empty result.",
                                 "count": 0, **args}
    elif hook == "no_output_file":
        assert not Path(result.parsed["mask_path"]).exists()
    else:
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    await bridge.stop()


@pytest.mark.anyio
async def test_timeout_crash_cancel_stop_and_callback(tmp_path):
    bridge = FakeBridge(tmp_path, {"slow": 0.2})
    await bridge.start()
    result = await bridge.call("calc.div", {"a": 1, "b": 2}, "slow", 0.01)
    assert result.parsed is None and result.raw_text is None and "timed out" in result.transport_error
    assert not (tmp_path / "slow").exists()
    bridge.fault = {"calc.div": {"crash": True}}
    result = await bridge.call("calc.div", {"a": 1, "b": 2}, "crash", 1)
    assert result.transport_error and not bridge.alive()["calculate"] and bridge.alive()["analysis"]
    assert (await bridge.call("calc.div", {}, "dead", 1)).transport_error
    await bridge.start()
    bridge.fault = {"slow": 1}
    with anyio.move_on_after(0.01) as cancelled:
        await bridge.call("ras.vectorize", {"mask_path": str(RASTERS / "mask_zero.tif"), "classes": [3]}, "cancel", 2)
    assert cancelled.cancel_called and not (tmp_path / "cancel").exists()
    async with anyio.create_task_group() as group:
        async def active():
            stopped = await bridge.call("calc.div", {"a": 1, "b": 2}, "stopped", 2)
            assert stopped.transport_error == "bridge stopped"
        group.start_soon(active)
        await anyio.sleep(0.01)
        await bridge.stop()
    assert not bridge._active and not (tmp_path / "stopped").exists()
    await bridge.start()
    calls = []
    async def callback(tool, args, session):
        calls.append((tool, args, session))
        return {"error_key": "callback"}
    bridge.fault = callback
    result = await bridge.call("calc.div", {"a": 4, "b": 2}, "cb", 1)
    assert result.parsed["ratio"] == 2 and result.parsed["error"] == "callback" and calls
    await bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("session", ["", "..", "../escape", "a/b", "a\\b", "C:\\escape", "/escape", "CON", "name."])
async def test_session_escape_is_rejected_before_writing(tmp_path, session):
    bridge = FakeBridge(tmp_path / "root")
    await bridge.start()
    with pytest.raises(ValueError, match="session"):
        await bridge.call("calc.div", {"a": 1, "b": 2}, session, 1)
    assert list(bridge.temp_root.iterdir()) == []
    await bridge.stop()


@pytest.mark.anyio
async def test_parallel_sessions_do_not_share_output_context(tmp_path):
    bridge = FakeBridge(tmp_path)
    await bridge.start()
    outputs = {}
    async def work(session):
        result = await bridge.call("ras.vectorize", {"mask_path": str(RASTERS / "mask_0123.tif"), "classes": [3]}, session, 10)
        outputs[session] = Path(result.parsed["vector_path"])
    async with anyio.create_task_group() as group:
        for session in ("one", "two", "three"):
            group.start_soon(work, session)
    for session, path in outputs.items():
        assert path.parent == tmp_path / session and path.is_file()
    assert len({sha256_file(path) for path in outputs.values()}) == 1
    await bridge.stop()


@pytest.mark.anyio
async def test_cpu_timeout_and_stop_join_worker_before_return(tmp_path, monkeypatch):
    import threading
    import time

    bridge = FakeBridge(tmp_path)
    await bridge.start()
    started = threading.Event()
    finished = threading.Event()
    output = tmp_path / "worker.txt"
    def worker(*args):
        started.set()
        time.sleep(0.08)
        output.write_bytes(b"complete")
        finished.set()
        return {"tool": "calc.div", "ratio": 0.5}
    monkeypatch.setattr(bridge, "_execute", worker)
    result = await bridge.call("calc.div", {"a": 1, "b": 2}, "timeout", 0.01)
    assert "timed out" in result.transport_error and result.parsed is None
    assert finished.is_set() and output.read_bytes() == b"complete"
    before = output.stat().st_mtime_ns
    started.clear()
    finished.clear()
    async with anyio.create_task_group() as group:
        async def call():
            result = await bridge.call("calc.div", {"a": 1, "b": 2}, "stop", 2)
            assert result.transport_error == "bridge stopped"
        group.start_soon(call)
        while not started.is_set():
            await anyio.sleep(0.001)
        await bridge.stop()
        assert finished.is_set() and output.stat().st_mtime_ns >= before
    final_mtime = output.stat().st_mtime_ns
    await anyio.sleep(0.1)
    assert output.stat().st_mtime_ns == final_mtime and not bridge._active


@pytest.mark.anyio
async def test_missing_guard_envelope_is_tool_specific(tmp_path):
    bridge = FakeBridge(tmp_path, {"missing_input_note": True})
    await bridge.start()
    result = await bridge.call("vec.intersect", {"vector_a_path": "a", "vector_b_path": "b"}, "s", 1)
    assert result.parsed == {"tool": "vec.intersect", "note": "No input data available; returning empty result.",
                             "intersection_count": 0, "intersecting_a_count": 0, "intersecting_b_count": 0,
                             "intersection_area_m2": 0.0, "intersection_path": None,
                             "vector_a_path": "a", "vector_b_path": "b"}
    await bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("inside", [True, False])
async def test_redirected_session_is_rejected_without_writing(tmp_path, directory_alias, inside):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside = root / "victim" if inside else outside
    outside.mkdir()
    link = root / "redirected"
    directory_alias(link, outside)
    bridge = FakeBridge(root)
    await bridge.start()
    first = await bridge.call("ras.vectorize", {"mask_path": str(RASTERS / "mask_0123.tif"), "classes": [3]}, "victim", 10)
    artifact = Path(first.parsed["vector_path"])
    artifact.write_bytes(b"existing victim artifact\n")
    before = artifact.read_bytes(), artifact.stat().st_mtime_ns
    contents = sorted(p.name for p in outside.iterdir())
    with pytest.raises(ValueError, match="session"):
        await bridge.call("ras.vectorize", {"mask_path": str(RASTERS / "mask_0123.tif"), "classes": [3]}, "redirected", 10)
    assert (artifact.read_bytes(), artifact.stat().st_mtime_ns) == before
    assert sorted(p.name for p in outside.iterdir()) == contents
    await bridge.stop()
