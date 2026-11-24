"""Offline reviewed-tool bridge, with deterministic synthetic perception.

fault is a hook dict, a tool->hook-dict map, or a callback
(tool, copied_args, session_dir_id)->hook-dict (sync or async).
Hooks: stub=<error string>, error_key=<error string>, missing_input_note=True,
no_output_file=True, stale_file=True, slow=<seconds>, crash=True.
stale_file preserves a previously seeded output without touching its bytes/mtime;
no_output_file suppresses writes and removes that tool's previous output, if any.
"""

import copy
import inspect
import json
import math
import os
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

import anyio
import numpy as np

from ddagent.dora_bridge import dora_compat as cpu
from ddagent.dora_bridge.base import BridgeResult, TaskLock
from ddagent.dora_bridge.normalize import normalize_tool_arguments
from ddagent.dora_bridge.paths import session_directory
from ddagent.timeutil import utc_now_iso

SERVERS = {"seg.building_damage": "perception", "seg.building_damage_opt_sar": "perception",
           "ras.area": "calculate", "ras.vectorize": "analysis", "vec.connected_components": "analysis",
           "vec.intersect": "analysis", "vec.buffer": "analysis", "calc.div": "calculate"}
FUNCTIONS = {"ras.area": cpu.ras_area, "ras.vectorize": cpu.ras_vectorize,
             "vec.connected_components": cpu.vec_connected_components, "vec.intersect": cpu.vec_intersect,
             "vec.buffer": cpu.vec_buffer, "calc.div": cpu.calc_div}
SCALAR_FUNCTIONS = {"calc.add": cpu.calc_add, "calc.mul": cpu.calc_mul, "calc.sub": cpu.calc_sub,
                    "calc.diff": cpu.calc_diff, "calc.greater_than": cpu.calc_greater_than,
                    "calc.volume": cpu.calc_volume, "logi.truck_trips": cpu.logi_truck_trips}
SERVERS.update(dict.fromkeys(SCALAR_FUNCTIONS, "calculate"))
FUNCTIONS.update(SCALAR_FUNCTIONS)
SERVERS["tool.chart_data"] = "calculate"
FUNCTIONS["tool.chart_data"] = cpu.tool_chart_data
@cpu._tool_guard("ras.count_pixels")
def _count_pixels(mask_path: str, classes: list[int]) -> str:
    # The local rasterio reader raises RasterioIOError for an absent file;
    # native skimage.imread raises FileNotFoundError (analysis.py L152–198).
    if not Path(mask_path).exists():
        raise FileNotFoundError(mask_path)
    return cpu.ras_count_pixels(mask_path, classes)


SPATIAL_STATS = {"ras.count_pixels": _count_pixels, "vec.max_polygon": cpu.vec_max_polygon}
SERVERS.update(dict.fromkeys(SPATIAL_STATS, "analysis"))
FUNCTIONS.update(SPATIAL_STATS)
COORDINATE_FUNCTIONS = {"ras.sample_point": cpu.ras_sample_point_tool,
                        "vec.pixel_to_world": cpu.vec_pixel_to_world}
SERVERS.update(dict.fromkeys(COORDINATE_FUNCTIONS, "analysis"))
FUNCTIONS.update(COORDINATE_FUNCTIONS)
VECTOR_FUNCTIONS = {"vec.centroid": cpu.vec_centroid_tool,
                    "vec.length": cpu.vec_length, "vec.perimeter": cpu.vec_perimeter,
                    "vec.filter_by_area": cpu.vec_filter_by_area, "vec.clip": cpu.vec_clip}
SERVERS.update(dict.fromkeys(VECTOR_FUNCTIONS, "analysis"))
FUNCTIONS.update(VECTOR_FUNCTIONS)


class FakeBridge(TaskLock):
    synthetic = True

    def __init__(self, temp_root: str | Path, fault: dict | Callable | None = None):
        super().__init__()
        self.temp_root = Path(temp_root).resolve()
        self.fault = fault
        self._alive = dict.fromkeys(SERVERS.values(), False)
        self._model = None
        self._active: set[anyio.CancelScope] = set()

    @asynccontextmanager
    async def service(self, tool: str) -> AsyncIterator[int]:
        self._require_lock()
        if tool not in SERVERS:
            raise ValueError("unsupported fake tool")
        yield os.getpid()

    async def start(self) -> None:
        self.temp_root.mkdir(parents=True, exist_ok=True)
        self._alive = dict.fromkeys(self._alive, True)
        self._model = None

    async def stop(self) -> None:
        self._alive = dict.fromkeys(self._alive, False)
        for scope in tuple(self._active):
            scope.cancel()
        # CPU workers use abandon_on_cancel=False. No writes continue after a
        # call returns or stop completes, including under caller cancellation.
        while self._active:
            await anyio.sleep(0)
        self._model = None

    def alive(self) -> dict[str, bool]:
        return self._alive.copy()

    async def call(self, tool: str, args: dict, session_dir_id: str, timeout_s: float) -> BridgeResult:
        if tool not in SERVERS:
            raise ValueError("unsupported fake tool")
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        directory = session_directory(self.temp_root, session_dir_id)
        if not isinstance(args, dict):
            raise ValueError("tool arguments must be a mapping")
        args = normalize_tool_arguments(copy.deepcopy(args))
        server = SERVERS[tool]
        started = utc_now_iso()
        deadline = time.monotonic() + timeout_s
        parsed, raw, error = None, None, None
        cold = server == "perception" and self._model != tool
        if not self._alive[server]:
            error = "server is not running"
        else:
            with anyio.CancelScope() as scope:
                self._active.add(scope)
                try:
                    with anyio.fail_after(timeout_s):
                        hooks = self.fault or {}
                        if callable(hooks):
                            hooks = hooks(tool, copy.deepcopy(args), session_dir_id)
                            if inspect.isawaitable(hooks):
                                hooks = await hooks
                            hooks = hooks or {}
                        elif tool in hooks:
                            hooks = hooks[tool]
                        elif any(key in SERVERS for key in hooks):
                            hooks = {}
                        if hooks.get("slow"):
                            await anyio.sleep(float(hooks["slow"]))
                        if hooks.get("crash"):
                            self._alive[server] = False
                            raise ConnectionError("synthetic server crash")
                        parsed = await anyio.to_thread.run_sync(
                            partial(self._execute, tool, args, directory, hooks), abandon_on_cancel=False)
                        if time.monotonic() >= deadline:
                            parsed = None
                            raise TimeoutError
                        # Serialize exactly as a real text JSON result: keys of
                        # the perception class map become strings.
                        raw = json.dumps(parsed, ensure_ascii=False)
                        parsed = json.loads(raw)
                        if server == "perception":
                            self._model = tool
                except TimeoutError:
                    error = "tool call timed out"
                except ConnectionError as exc:
                    error = str(exc)
                finally:
                    self._active.discard(scope)
            if scope.cancel_called:
                parsed, raw, error = None, None, "bridge stopped"
        return BridgeResult(tool=tool, parsed=parsed, raw_text=raw, started_at=started, ended_at=utc_now_iso(),
                            server=server, pid=os.getpid() if error is None else None, cold_start=cold,
                            transport_error=error)

    def _execute(self, tool: str, args: dict, directory: Path, hooks: dict) -> dict:
        output_token = cpu.OUTPUT_DIR.set(directory)
        suppress_token = cpu.SUPPRESS_OUTPUT.set(bool(hooks.get("no_output_file") or hooks.get("stale_file")))
        try:
            if hooks.get("stub"):
                return cpu._stub_result(tool, error=str(hooks["stub"]), **args)
            if hooks.get("missing_input_note"):
                def missing(**kwargs):
                    raise FileNotFoundError("synthetic missing input")
                missing.__signature__ = inspect.Signature(
                    [inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY) for name in args])
                return json.loads(cpu._tool_guard(tool)(missing)(**args))
            directory.mkdir(parents=True, exist_ok=True)
            if tool.startswith("seg."):
                result = self._segment(tool, args, directory)
            else:
                result = FUNCTIONS[tool](**args)
                if isinstance(result, str):
                    result = json.loads(result)
            if hooks.get("no_output_file"):
                output_key = {"seg.building_damage": "mask_path", "seg.building_damage_opt_sar": "mask_path",
                              "ras.vectorize": "vector_path", "vec.intersect": "intersection_path",
                              "vec.buffer": "buffer_path", "vec.length": "table_path", "vec.perimeter": "table_path"}.get(tool)
                if output_key and result.get(output_key):
                    path = Path(result[output_key])
                    cpu._safe_output(path)
                    path.unlink(missing_ok=True)
            if hooks.get("error_key"):
                result["error"] = str(hooks["error_key"])
            return result
        finally:
            cpu.SUPPRESS_OUTPUT.reset(suppress_token)
            cpu.OUTPUT_DIR.reset(output_token)

    def _segment(self, tool: str, args: dict, directory: Path) -> dict:
        # Envelope/naming/save rules: perception.py L98–133, L256–303;
        # _meta keys: L40–64 (0463254, Apache-2.0). Synthetic CPU timings only.
        try:
            pre, post = cpu.imread(args["pre_image_path"]), cpu.imread(args["post_image_path"])
            if pre.shape[:2] != post.shape[:2]:
                raise ValueError("Sizes of tensors must match except in dimension 0.")
            # Intensity-derived blocks: same bytes at a different input path
            # produce the same mask. No real model/checkpoint/data is accessed.
            height, width = pre.shape[:2]
            row, col = np.indices((height, width))
            seed = (int(np.sum(pre, dtype=np.uint64)) + int(np.sum(post, dtype=np.uint64))) % 4
            mask = ((row // max(1, height // 4) + col // max(1, width // 4) + seed) % 4).astype(np.uint8)
            base = "seg_building_damage_optsar_mask" if tool.endswith("opt_sar") else "seg_building_damage_mask"
            path = directory / cpu._unique_name(base, args["pre_image_path"], args["post_image_path"])
            reference = None if tool.endswith("opt_sar") else args["pre_image_path"]
            path = cpu._save_mask(mask, path, reference_raster=reference)
            worker = re.search(r"(?:^|/|\\)workers(?:/|\\)w(\d+)(?:/|\\|$)", str(self.temp_root))
            return {"tool": tool, "mask_path": str(path),
                    "classes": {1: "intact", 2: "partially damaged", 3: "totally destroyed"},
                    "_meta": {"question_id": directory.name, "worker_id": int(worker.group(1)) if worker else 0,
                              "pid": os.getpid(), "gpu_slot": "cpu", "lock_wait_ms": 0.0, "forward_ms": 0.0}}
        except Exception as exc:
            return cpu._stub_result(tool, error=str(exc), **args)
