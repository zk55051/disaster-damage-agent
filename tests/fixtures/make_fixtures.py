"""Deterministic synthetic contracts (T01); raster/bridge fixtures follow in T05."""

import json
from pathlib import Path


def contract_examples() -> dict:
    """Small fabricated receipts, with no real task, image or answer data."""
    digest = "a" * 64
    at = "2026-11-26T10:00:00.123Z"
    scope = {"run_id": "synthetic-G2-rep1", "task_id": "synthetic_0001_task0",
             "attempt_id": "a1", "session": "s-7f3a09c1d2e4b5a6"}
    ref = {"keypath": ["pre_image", "image_path"], "rel_path": "images/synthetic/pre.tif",
           "role": "pre_image"}
    event = {"guard": "pre", "check": "P6", "code": "E-03", "action": "rewrite",
             "enforced": True, "source": "model", "message": "GSD bound to source image",
             "detail": {"arg": "pixel_size_m", "llm_value": 0.8, "bound_value": 0.3,
                        "source": "input_data.pre_image.pixel_size_m"}}
    error = {"code": "E-06", "message": "synthetic stub", "retryable": False,
             "source": "tool", "subcode": "oom"}
    observation = {"status": "ok", "tool": "seg_building_damage", "step": 0,
                   "result": {"tool": "seg.building_damage", "mask_path": "@s0.mask_path",
                              "classes": {"1": "intact", "2": "partially damaged", "3": "totally destroyed"}},
                   "artifacts": [{"handle": "@s0.mask_path", "kind": "raster_mask", "valid_empty": False}],
                   "notes": []}
    answer = {"synthetic_component_count": 2, "synthetic_area_m2": 0.18}
    evidence = {"synthetic_component_count": "@s1.count", "synthetic_area_m2": "@s1.total_area_m2"}
    env = {"ddagent_git_commit": "b" * 40, "ddagent_dirty": False, "dora_commit": "c" * 40,
           "dora_inference_patch": "none", "python": "3.11.18", "platform": "synthetic",
           "torch": None, "cuda": None, "driver": None, "gpu_name": None,
           "checkpoints": {"synthetic.safetensors": digest}, "pip_freeze_sha256": digest,
           "gateway_config_sha256": digest, "contracts_sha256": digest, "whitelist_sha256": digest,
           "runtime_prompts_sha256": digest, "preregistration_sha256": None}
    return {
        "InputRef": ref,
        "PublicTask": {"schema_version": "1.0", "task_id": scope["task_id"], "sample_id": "synthetic_0001",
                       "event_id": "synthetic", "split": "dev", "task_category": "synthetic area",
                       "task_category_code": "T1", "question": "Compute the synthetic area.",
                       "answer_fields": {"synthetic_area_m2": "scalar_continuous"}, "answer_format": {},
                       "metadata": {"input_data": {"pre_image": {"image_path": "@in.pre_image.image_path"}}},
                       "input_handles": {"@in.pre_image.image_path": ref}, "source_sha256": digest},
        "Session": {**scope, "group": "G2", "profile": "bind", "created_at": at,
                    "deadline_at": "2026-11-26T10:12:00.123Z", "state": "open",
                    "state_history": [{"state": "open", "at": at, "reason": "created"}],
                    "next_step": 0, "answer_retries_left": 2, "submitted_by": None,
                    "public_task_sha256": digest, "client": "local_runner"},
        "InputRecord": {"handle": "@in.pre_image.image_path", "role": "pre_image",
                        "rel_path": ref["rel_path"], "abs_path": "/synthetic/pre.tif", "sha256": digest,
                        "declared": {"modality": "optical", "pixel_size_m": 0.3,
                                     "spatial_coordinate_system": "EPSG:32628", "band_info": ["R", "G", "B"],
                                     "timestamp": None},
                        "file": {"format": "GTiff", "width": 64, "height": 64, "bands": 3,
                                 "dtype": "uint8", "crs": "EPSG:32628", "transform": [0.3, 0, 100, 0, -0.3, 100],
                                 "is_projected": True, "linear_unit": "metre", "feature_count": None},
                        "frame": "world:EPSG:32628"},
        "Artifact": {"handle": "@s0.mask_path", "key": "synthetic/receipt/a1/@s0.mask_path",
                     "call_id": "c-0000", "output_key": "mask_path", "kind": "raster_mask",
                     "producer": {"tool": "seg.building_damage", "step_idx": 0, "category": "perception"},
                     "inputs": [{"param": "pre_image_path", "handle": "@in.pre_image.image_path", "sha256": digest}],
                     "path": "runs/synthetic/artifacts/c-0000/mask.tif", "sha256": digest, "format": "GTiff",
                     "size_bytes": 100, "shape": [64, 64], "dtype": "uint8", "value_set": [0, 1, 2, 3],
                     "class_schema": {"1": "intact", "2": "partially damaged", "3": "totally destroyed"},
                     "grid_source": "@in.pre_image.image_path", "file_georeferenced": True,
                     "frame": "world:EPSG:32628", "gsd_m": 0.3, "gsd_source": "input_data.pre_image.pixel_size_m",
                     "feature_count": None, "valid_empty": False, "warnings": [],
                     "cache": {"hit": False, "cache_key": None}, "created_at": at},
        "GuardEvent": event, "ErrorObject": error, "Observation": observation,
        "ToolCallRecord": {"call_id": "c-0000", "step_idx": 0, "scope": scope, "group": "G2", "profile": "bind",
                           "tool_alias": "seg_building_damage", "tool": "seg.building_damage",
                           "llm_raw_args": {"pre_image_path": "@in.pre_image.image_path"},
                           "resolved_args": {"pre_image_path": "/synthetic/pre.tif"}, "bindings": [],
                           "status": "SUCCEEDED", "executed": True, "idempotent_of": None, "error": None,
                           "guard_events": [event], "shadow_events": [], "raw_output": {"mask_path": "/synthetic/mask.tif"},
                           "outputs": ["@s0.mask_path"], "observation": observation,
                           "metrics": {"started_at": at, "ended_at": at, "runtime_s": 0.0, "lock_wait_s": 0.0,
                                       "cold_start": False, "peak_vram_mb": None, "vram_baseline_mb": None,
                                       "peak_rss_mb": 20.0, "cache_hit": False},
                           "cache_key": None, "idempotency_key": digest},
        "SubmitRecord": {"seq": 0, "at": at, "submitted_by": "agent", "answer": answer, "evidence": evidence,
                         "verdict": "accepted", "events": [], "shadow_events": [],
                         "rewritten": {"synthetic_area_m2": {"from": 0.2, "to": 0.18, "ref": "@s1.total_area_m2"}},
                         "retries_left_after": 2, "evidence_url": None},
        "EnvSnapshot": env,
        "ReplayRecord": {"scope": scope, "group": "G2", "profile": "bind", "client": "local_runner",
                         "state": "closed", "close_reason": "done", "public_task_sha256": digest,
                         "calls": ["c-0000"], "final": {"answer": answer, "evidence": evidence, "verdict": "accepted",
                                                          "submitted_by": "agent", "answer_resolved": answer},
                         "counts": {"calls": 1, "rejected": 0, "failed": 0, "replayed": 0, "cache_hits": 0,
                                    "rewrites": 1, "shadow_violations": 0},
                         "timing": {"created_at": at, "closed_at": at, "wall_s": 0.0, "tool_s": 0.0, "lock_wait_s": 0.0},
                         "resources": {"peak_vram_mb": None, "peak_rss_mb": 20.0}, "llm": {}, "env": env,
                         "replay_levels": {"L1": True, "L2": "not_run", "L3": "not_run"}},
        "RunIndexLine": {**{key: scope[key] for key in ("run_id", "task_id", "attempt_id")}, "group": "G2",
                         "client": "local_runner", "state": "closed", "wall_s": 0.0, "n_calls": 1,
                         "n_rejected": 0, "n_failed": 0, "submitted_by": "agent", "verdict": "accepted", "closed_at": at},
    }


def write_fake_dora_tools() -> None:
    """Source only: deliberate import/raise traps prove extraction never executes it."""
    source = '''from typing import Annotated

from nonexistent_dora_dependency import _tool_guard, make_default, mcp

raise RuntimeError("AST ONLY: never execute this module")

@_tool_guard("fake.measure")
@mcp.tool(name="fake.measure", description="  Original description.\\n第二行  ")
def measure(image_path: Annotated[str, "Path input"], classes: list[int] = None,
            scale: float = 0.3, options: dict = {"active": True}, factory=make_default()):  # noqa: B006, B008
    return image_path

@mcp.tool(name="fake.async", description="Async tool")
@_tool_guard("fake.async")
async def other(a: int, /, *items: str, flag: bool = False, required_kw: str, **extras):
    return a
'''
    target = Path(__file__).with_name("fake_dora_tools") / "analysis.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    Path(__file__).with_name("contracts.json").write_text(
        json.dumps(contract_examples(), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n",
    )
    write_fake_dora_tools()
