"""Development-only diagnostic replay. This is not the T07/T08 executor."""

import copy
import math
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time
from functools import partial
from importlib import metadata
from pathlib import Path
from uuid import uuid4

import anyio
import numpy as np
import rasterio

from ddagent.config import PathsConfig
from ddagent.contracts.export import _replace
from ddagent.data.io import contained_path, image_relative, json_bytes, publish_files, read_json
from ddagent.dora_bridge.base import Bridge
from ddagent.dora_bridge.patch_status import patch_status
from ddagent.dora_bridge.paths import session_directory, unaliased_child
from ddagent.eval.dora_compat import TAU_A, TAU_R, normalize_tool_name
from ddagent.gateway.monitor import ResourceSampler
from ddagent.hashing import sha256_file
from ddagent.prereg.snapshot import project_paths
from ddagent.raster.inspect import inspect_raster
from ddagent.raster.validate import mask_stats, validate_mask
from ddagent.timeutil import parse_iso, utc_now_iso

SIMPLE_TOOLS = {"ras.area", "ras.vectorize", "vec.connected_components"}


def load_case(project_root: Path, task_id: str, paths_config: str | Path = "configs/paths.yaml"
              ) -> tuple[PathsConfig, dict, dict, list[dict], int]:
    paths = project_paths(project_root, paths_config)
    split = read_json(paths.event_split)
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+_task\d+", task_id)
            or task_id not in split["dev_task_ids"]
            or task_id in set(split.get("test_task_ids_all", [])) | set(split.get("test_task_ids", []))
            or set(split["dev_events"]) & set(split["test_events"])):
        raise ValueError("smoke accepts development task IDs only")
    # This import AND every gold read occur after the split check. No test
    # manifest is opened. Gold never reaches the bridge/monitor packages.
    from ddagent.data.gold import iter_gold_steps, iter_gold_tasks

    matches = [(sample, task) for _, sample, index, task in iter_gold_tasks(paths.data_full)
               if f"{sample['sample_id']}_task{index}" == task_id]
    if len(matches) != 1:
        raise ValueError("development task not found uniquely")
    sample, task = matches[0]
    steps = [{**step, "call": normalize_tool_name(step["call"])} for step in iter_gold_steps(task)]
    index = next((i for i, step in enumerate(steps) if step["call"].startswith("seg.building_damage")), None)
    if index is None:
        raise ValueError("development task has no building damage perception step")
    if steps[index]["call"] not in {"seg.building_damage", "seg.building_damage_opt_sar"}:
        raise ValueError("unsupported building damage tool")
    return paths, sample, task, steps, index


def _input_path(public: Path, value: str) -> str:
    # Deliberately preserve DORA's images/ prefix rule, including a literal
    # leading 'images' component in rel_path. Do not strip/guess basenames.
    return str(contained_path(public, image_relative(value)))


def _walk(value, path=()):
    yield path, value
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(item, (*path, key))
    elif isinstance(value, list):
        for key, item in enumerate(value):
            yield from _walk(item, (*path, key))


def _get(value, path):
    for key in path:
        value = value[key]
    return value


def _equal(pred, gold):
    if isinstance(gold, bool):
        return isinstance(pred, bool) and pred == gold
    if isinstance(gold, (int, float)) and isinstance(pred, (int, float)) and not isinstance(pred, bool):
        return math.isfinite(float(gold)) and math.isfinite(float(pred)) and abs(pred - gold) <= 1e-9 * (abs(gold) or 1)
    if isinstance(gold, dict):
        return isinstance(pred, dict) and pred.keys() == gold.keys() and all(_equal(pred[k], v) for k, v in gold.items())
    if isinstance(gold, list):
        return isinstance(pred, list) and len(pred) == len(gold) and all(_equal(p, g) for p, g in zip(pred, gold, strict=True))
    return type(pred) is type(gold) and pred == gold


def map_numbers(task: dict, steps: list[dict], outputs: dict[int, dict]) -> dict:
    """04 §6: discover provenance in GOLD obs; read PRED from this replay."""
    numbers = {}
    for field, gold in task["final_answer"].items():
        matches = [(i, path) for i, step in enumerate(steps)
                   for path, value in _walk(step.get("obs", {})) if _equal(value, gold)]
        mapping = matches[-1] if matches else None
        pred = None
        state = "unmapped" if mapping is None else "not_replayed"
        if mapping is not None and mapping[0] in outputs:
            try:
                pred = _get(outputs[mapping[0]], mapping[1])
                state = "mapped"
            except (KeyError, IndexError, TypeError):
                state = "missing_output_field"
        numeric = (isinstance(pred, (int, float)) and not isinstance(pred, bool)
                   and isinstance(gold, (int, float)) and not isinstance(gold, bool)
                   and math.isfinite(pred) and math.isfinite(gold))
        error = abs(pred - gold) if numeric else None
        numbers[field] = {"pred": pred, "gold": gold, "abs_err": error,
                          "rel_err": (error / abs(gold) if gold else (0.0 if error == 0 else None)) if numeric else None,
                          "official_pass": error <= TAU_A + TAU_R * abs(gold) if numeric else None,
                          "mapping": {"gold_step": mapping[0], "key_path": list(mapping[1])} if mapping else None,
                          "status": state}
    return numbers


def _envelope(result) -> tuple[bool, bool, str | None]:
    parsed = result.parsed
    stub = bool(parsed and parsed.get("status") == "stub")
    message = result.transport_error
    if not message:
        if not isinstance(parsed, dict):
            message = "tool result is not a JSON object"
        elif stub or parsed.get("error"):
            message = str(parsed.get("error") or "tool returned stub")
        elif parsed.get("tool") != result.tool:
            message = "missing or mismatched tool envelope"
        elif result.tool.startswith("seg.") and not isinstance(parsed.get("classes"), dict):
            message = "missing perception classes"
        elif result.tool == "ras.area" and "area_m2" not in parsed:
            message = "missing area_m2"
        elif result.tool == "vec.connected_components" and "count" not in parsed:
            message = "missing count"
        elif any(text in str(parsed.get("note", "")).lower()
                 for text in ("no input data", "no raster data", "no input vector")):
            message = str(parsed["note"])
    return stub, "out of memory" in (message or "").lower(), message


def _archive(path_value, directory, destination, started_at, mtime_tolerance_s):
    if not isinstance(path_value, str) or not path_value:
        raise ValueError("missing output path")
    path = Path(path_value)
    if path.parent != directory or unaliased_child(directory, path.name) != path:
        raise ValueError("output path is outside the current session")
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("missing or empty output artifact")
    if path.stat().st_mtime + mtime_tolerance_s < parse_iso(started_at).timestamp():
        raise ValueError("stale output artifact")
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / path.name
    staging = target.with_name(target.name + ".tmp")
    # All raster/PIL handles are closed by callers before copy/replace.
    try:
        shutil.copyfile(path, staging)
        _replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    return target


def _validate_and_archive(result, directory, destination, pre, tolerance):
    path_value = result.parsed.get("mask_path")
    if not isinstance(path_value, str):
        raise ValueError("missing mask_path")
    source = Path(path_value)
    # Resolve boundary BEFORE opening output contents.
    if source.parent != directory:
        raise ValueError("mask path is outside the current session")
    unaliased_child(directory, source.name)
    reference = inspect_raster(pre)
    issues = validate_mask(source, (reference.height, reference.width), {0, 1, 2, 3})
    if issues:
        raise ValueError("; ".join(issues))
    info = inspect_raster(source)
    if info.format == "GTiff" and (info.crs != reference.crs or info.transform != reference.transform):
        raise ValueError("GeoTIFF CRS/transform differs from pre image")
    if info.format not in {"GTiff", "PNG"}:
        raise ValueError("unsupported mask format")
    target = _archive(path_value, directory, destination, result.started_at, tolerance)
    return {"mask_path": str(target), "mask_sha256": sha256_file(target), "mask_valid": True,
            "mask_stats": mask_stats(target),
            "grid": {"source": str(pre), "crs": reference.crs, "transform": reference.transform,
                     "file_georeferenced": info.crs is not None}}


def _pixel_difference(first, second):
    changed = total = 0
    with rasterio.open(first) as a, rasterio.open(second) as b:
        for _, window in a.block_windows(1):
            x, y = a.read(1, window=window), b.read(1, window=window)
            changed += int(np.count_nonzero(x != y))
            total += x.size
    return changed / total


def stage1_gates(runs: list[dict], synthetic: bool) -> dict:
    all_ok = bool(runs) and all(run["error"] is None and run["mask_valid"] for run in runs)
    hashes = [run["mask_sha256"] for run in runs]
    identical = bool(hashes) and all(hashes) and len(set(hashes)) == 1
    resources = bool(runs) and all(run.get("peak_vram_mb") is not None and run.get("gpu_total_mb") is not None
                    and 15 * 1024 <= run["gpu_total_mb"] <= 17 * 1024 and run.get("gpu_execution") for run in runs)
    vram_ok = resources and all(run["peak_vram_mb"] < 14 * 1024 for run in runs)
    gate1 = "fail" if not all_ok or not identical or (resources and not vram_ok) else (
        "pass" if len(runs) >= 5 and resources and not synthetic else "unverified")
    target = all_ok and all(run["runtime_s"] is not None and run["runtime_s"] <= 90 for run in runs)
    hard = all_ok and all(run["runtime_s"] is not None and run["runtime_s"] <= 240
                              and not run["transport_error"] for run in runs)
    return {"1": {"status": gate1, "runs": len(runs), "five_consecutive": len(runs) >= 5 and all_ok,
                  "hashes_identical": identical, "vram_verified_on_16gb_device": bool(resources and not synthetic),
                  "peak_below_14gib": bool(vram_ok) if resources and not synthetic else None,
                  "reason": "requires >=5 successful identical masks and measured 16 GiB GPU; synthetic is not GPU evidence"},
            "2": {"status": "fail" if not all_ok else ("unverified" if synthetic else "pass"),
                  "mask_validation_ok": all_ok, "scope": "shape/dtype/values/georeference or PNG grid source"},
            "3": {"status": "fail" if not target or not hard else "unverified",
                  "perception_target_90s": target, "perception_hard_limit_240s": hard,
                  "demo_warm_e2e_180s": None, "scope": "RPC wall time, model load included; full demo end-to-end not measured"}}


def environment_snapshot(root: Path, resources: dict, checkpoint: Path | None = None,
                         gateway_config: str | Path = "configs/gateway.yaml") -> dict:
    def git(directory, *args):
        try:
            result = subprocess.run(["git", "-C", str(directory), *args], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=10)
            return result.stdout.strip() if result.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    def version(name):
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return None
    from ddagent.hashing import canonical_json, sha256_bytes, sha256_text
    def file_hash(path):
        return sha256_file(path) if path.is_file() else None
    try:
        freeze = subprocess.run([sys.executable, "-m", "pip", "freeze", "--all"],
                                capture_output=True, timeout=30, check=True)
        freeze_hash = sha256_bytes(freeze.stdout)
    except (OSError, subprocess.SubprocessError):
        freeze_hash = None
    dirty = git(root, "status", "--porcelain")
    gateway = Path(gateway_config)
    if not gateway.is_absolute():
        gateway = root / gateway
    prompt_files = sorted((root / "prompts/runtime").rglob("*"))
    prompt_hashes = {p.relative_to(root).as_posix(): sha256_file(p) for p in prompt_files if p.is_file()}
    return {"partial": True, "ddagent_git_commit": git(root, "rev-parse", "HEAD"),
            "ddagent_dirty": bool(dirty) if dirty is not None else None,
            "dora_commit": git(root / "third_party/DORA", "rev-parse", "HEAD"),
            "dora_inference_patch": patch_status(root / "third_party/DORA"),
            "python": platform.python_version(), "platform": platform.platform(),
            "torch": version("torch"), "cuda": None, "driver": resources.get("driver"),
            "gpu_name": resources.get("gpu_name"),
            "checkpoints": {checkpoint.name: sha256_file(checkpoint)} if checkpoint and checkpoint.is_file() else {},
            "contracts_sha256": file_hash(root / "configs/tool_contracts.json"),
            "pip_freeze_sha256": freeze_hash, "gateway_config_sha256": file_hash(gateway),
            "whitelist_sha256": file_hash(root / "configs/tool_whitelist.json"),
            "runtime_prompts_sha256": sha256_text(canonical_json(prompt_hashes)) if prompt_hashes else None,
            "preregistration_sha256": file_hash(root / "configs/preregistration.json"),
            "unavailable": "CUDA/build, unmeasured hashes and checkpoints remain null/empty; no complete EnvSnapshot claimed"}


def _replay_args(step, references, outputs, mask, vector):
    def replace(value):
        if isinstance(value, str):
            if value in references:
                return references[value]
            match = re.fullmatch(r"<(.+)> from trajectory\[(\d+)\]\.obs", value)
            if match:
                raise ValueError("Q-004 trajectory index convention unresolved; numeric reference not replayed")
            return value
        if isinstance(value, dict):
            return {k: replace(v) for k, v in value.items()}
        if isinstance(value, list):
            return [replace(v) for v in value]
        return value
    args = copy.deepcopy(step.get("args", {}))
    # These two path roles are unambiguous in T06's restricted simple chain;
    # they do not require guessing Q-004's trajectory[N] numbering convention.
    if step["call"] in {"ras.area", "ras.vectorize"}:
        args["mask_path"] = mask
    if step["call"] == "vec.connected_components":
        if not vector:
            raise ValueError("no vector from this replay for connected_components")
        args["vector_path"] = vector
    return replace(args)


async def run_smoke(project_root: str | Path, task_id: str, *, runs: int = 5, mode: str = "persistent",
                    out: str | Path | None = None, paths_config="configs/paths.yaml", bridge: Bridge | None = None,
                    sampler_factory=ResourceSampler, gpu_index: int = 0, timeout_s: float = 240,
                    mtime_tolerance_s: float = 1, bridge_options: dict | None = None,
                    gateway_config: str | Path = "configs/gateway.yaml") -> dict:
    if runs < 1 or not math.isfinite(timeout_s) or timeout_s <= 0 or timeout_s > 240:
        raise ValueError("runs must be positive; timeout must be in (0, 240]")
    root = Path(project_root).resolve()
    paths, _, task, steps, seg_index = load_case(root, task_id, paths_config)
    perception = steps[seg_index]
    args = {key: _input_path(paths.data_public, value) for key, value in perception["args"].items()}
    pre = Path(args["pre_image_path"])
    if bridge is None:
        from ddagent.dora_bridge.stdio_bridge import StdioBridge

        bridge = StdioBridge(paths.bridge_tmp, paths.data_public, root / "configs/tool_contracts.json",
                             mode=mode, **(bridge_options or {}))
    output = Path(out) if out else paths.artifacts / "day1_report.json"
    if not output.is_absolute():
        output = root / output
    token = "smoke_" + uuid4().hex
    artifacts = output.parent / "smoke" / token
    synthetic = getattr(bridge, "synthetic", False)
    records, replay, replay_outputs = [], [], {}
    references = {}
    first_success = None
    startup = time.monotonic()
    startup_error = None
    try:
        await bridge.start()
    except Exception as exc:
        startup_error = f"{type(exc).__name__}: {exc}"
    startup_s = time.monotonic() - startup
    try:
        for index in range(runs):
            session = f"{token}_{index + 1}"
            record = {"session_dir_id": session, "peak_vram_mb": None, "vram_baseline_mb": None,
                      "peak_rss_mb": None, "samples": [], "resource_errors": [], "runtime_s": None,
                      "cold_start": None, "mask_sha256": None, "mask_valid": False, "mask_path": None,
                      "stub": False, "oom": False, "error": None, "transport_error": None,
                      "pid": None, "gpu_execution": False, "gpu_total_mb": None}
            run_started = time.monotonic()
            try:
                async with bridge.locked():
                    directory = session_directory(bridge.temp_root, session)
                    init_started = time.monotonic()
                    async with bridge.service(perception["call"]) as pid:
                        record["initialization_s"] = time.monotonic() - init_started
                        with sampler_factory(gpu_index, pid) as sampler:
                            called = time.monotonic()
                            result = await bridge.call(perception["call"], args, session, timeout_s)
                            record["runtime_s"] = time.monotonic() - called
                        resources = sampler.result
                        record.update({k: v for k, v in resources.items() if k != "errors"})
                        record["resource_errors"] = resources.get("errors", [])
                        record.update(cold_start=result.cold_start, pid=result.pid,
                                      transport_error=result.transport_error, raw_text=result.raw_text)
                        record["stub"], record["oom"], record["error"] = _envelope(result)
                        meta = (result.parsed or {}).get("_meta", {})
                        record["gpu_execution"] = (not synthetic and isinstance(meta.get("gpu_slot"), int)
                                                    and meta.get("pid") == pid)
                        record["forward_runtime_s"] = meta["forward_ms"] / 1000 if "forward_ms" in meta else None
                        if record["error"] is None:
                            saved = await anyio.to_thread.run_sync(partial(_validate_and_archive,
                                result, directory, artifacts / f"run_{index + 1:03d}", pre, mtime_tolerance_s))
                            record.update(saved)
                            if first_success is None:
                                first_success = record
                                replay_outputs[seg_index] = {**result.parsed, "mask_path": record["mask_path"]}
                                for path, value in _walk(perception.get("obs", {})):
                                    if isinstance(value, str):
                                        try:
                                            references[value] = _get(replay_outputs[seg_index], path)
                                        except (KeyError, TypeError, IndexError):
                                            pass
            except Exception as exc:
                record["error"] = f"{type(exc).__name__}: {exc}"
                if record["runtime_s"] is None:
                    record["transport_error"] = record["error"]
            record["run_wall_s"] = time.monotonic() - run_started
            records.append(record)
        vector = None
        if first_success is not None:
            for step_index in range(seg_index + 1, len(steps)):
                step = steps[step_index]
                entry = {"gold_step": step_index, "tool": step["call"], "error": None}
                if step["call"] not in SIMPLE_TOOLS:
                    entry.update(error="unsupported simple-chain tool; replay stopped", unsupported=True)
                    replay.append(entry)
                    break
                try:
                    call_args = _replay_args(step, references, replay_outputs, first_success["mask_path"], vector)
                    async with bridge.locked():
                        result = await bridge.call(step["call"], call_args, first_success["session_dir_id"], timeout_s)
                        _, _, error = _envelope(result)
                        if error:
                            raise ValueError(error)
                        parsed = copy.deepcopy(result.parsed)
                        if step["call"] == "ras.vectorize":
                            directory = session_directory(bridge.temp_root, first_success["session_dir_id"])
                            target = await anyio.to_thread.run_sync(partial(_archive, parsed.get("vector_path"), directory,
                                artifacts / "chain" / str(step_index), result.started_at, mtime_tolerance_s))
                            vector = parsed["vector_path"] = str(target)
                            entry["sha256"] = await anyio.to_thread.run_sync(sha256_file, target)
                        replay_outputs[step_index] = parsed
                        entry.update(args=call_args, parsed=parsed, pid=result.pid)
                        for path, value in _walk(step.get("obs", {})):
                            if isinstance(value, str):
                                try:
                                    references[value] = _get(parsed, path)
                                except (KeyError, IndexError, TypeError):
                                    pass
                except Exception as exc:
                    entry["error"] = f"{type(exc).__name__}: {exc}"
                replay.append(entry)
                if entry["error"]:
                    break
    finally:
        await bridge.stop()
    for record in records:
        record["pixel_difference_rate"] = None
        if first_success is not None and record["mask_sha256"] and record["mask_sha256"] != first_success["mask_sha256"]:
            record["pixel_difference_rate"] = await anyio.to_thread.run_sync(_pixel_difference,
                first_success["mask_path"], record["mask_path"])
    warm = [r["runtime_s"] for r in records if r["cold_start"] is False and r["error"] is None]
    cold = [r["runtime_s"] for r in records if r["cold_start"] is True and r["runtime_s"] is not None]
    timed = [r["runtime_s"] for r in records if r["runtime_s"] is not None]
    gates = stage1_gates(records, synthetic)
    checkpoint = paths.data_public / "checkpoints" / (perception["call"].replace(".", "_") + ".safetensors")
    facts = next((record for record in records if record.get("driver")), first_success or {})
    env = await anyio.to_thread.run_sync(lambda: environment_snapshot(root, facts, checkpoint, gateway_config))
    report = {"created_at": utc_now_iso(), "task_id": task_id, "split": "dev", "mode": mode,
              "synthetic": synthetic, "resource_units": "MiB (bytes / 1024**2)",
              "bridge_startup_s": startup_s, "startup_error": startup_error, "runs": records,
              "summary": {"all_ok": all(r["error"] is None and r["mask_valid"] for r in records)
                                    and all(not entry["error"] for entry in replay),
                          "perception_all_ok": all(r["error"] is None and r["mask_valid"] for r in records),
                          "chain_ok": first_success is not None and all(not entry["error"] for entry in replay),
                          "hashes_identical": gates["1"]["hashes_identical"],
                          "max_runtime_s": max(timed) if timed else None,
                          "warm_runtime_s_median": statistics.median(warm) if warm else None,
                          "cold_runtime_s": cold, "successes": sum(r["error"] is None for r in records),
                          "failures": sum(r["error"] is not None for r in records)},
              "numbers": map_numbers(task, steps, replay_outputs), "replay": replay, "env": env, "gates": gates,
              "stage1_pass": all(gate["status"] == "pass" for gate in gates.values()),
              "measurement_scope": "perception RPC plus supported partial CPU replay; not the full AgentArts demo"}
    await anyio.to_thread.run_sync(lambda: publish_files({output: json_bytes(report)}))
    return report
