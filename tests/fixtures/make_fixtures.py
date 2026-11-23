"""Deterministic, generated-only contracts and small offline image fixtures."""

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


def make_data_root(root: Path) -> None:
    """Fabricated six-sample/four-event DORA root; never copy real data."""
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.transform import from_origin

    images = root / "images" / "synthetic"
    images.mkdir(parents=True, exist_ok=True)
    (root / "tasks").mkdir(exist_ok=True)
    (root / "checkpoints").mkdir(exist_ok=True)
    (root / "checkpoints/synthetic.txt").write_text("Synthetic placeholder; contains no weights.\n", encoding="utf-8", newline="\n")
    pixels = np.random.default_rng(20261123).integers(0, 255, (3, 64, 64), dtype="uint8")
    for name in ("pre", "post", "sar", "different", "mask", "zero"):
        data = pixels.copy()
        if name == "different":
            data = data[:, :32, :32]
        elif name in ("mask", "zero"):
            data = (pixels[:1] % 4) if name == "mask" else np.zeros((1, 64, 64), dtype="uint8")
        with rasterio.open(images / f"{name}.tif", "w", driver="GTiff", height=data.shape[1],
                           width=data.shape[2], count=data.shape[0], dtype="uint8", crs="EPSG:32628",
                           transform=from_origin(100, 100, 0.3, 0.3)) as dst:
            dst.write(data)
    Image.fromarray(pixels.transpose(1, 2, 0)).save(images / "post.png")
    (images / "osm.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "Synthetic clinic"},
         "geometry": {"type": "Point", "coordinates": [-16, 28]}}]}), encoding="utf-8", newline="\n")
    from ddagent.data.dora_compat import TASKS

    samples = []
    for idx, sample_id in enumerate(("synthetic_alpha_01", "synthetic_alpha_02", "synthetic_beta_01",
                                     "synthetic_beta_02", "synthetic_gamma_01", "synthetic_irregular")):
        sar = idx % 2 == 1
        seg = "seg.building_damage_opt_sar" if sar else "seg.building_damage"
        step = {"call": seg, "args": {"pre_image_path": "synthetic/pre.tif",
                                     "post_image_path": "synthetic/sar.tif" if sar else "synthetic/post.png"},
                "obs": {"mask_path": "synthetic/mask.tif"}}
        area = {"call": "ras.area", "args": {"classes": [3], "pixel_size_m": 0.3}, "obs": {"area_m2": 1.8}}
        trajectory = [step, area] if idx % 2 == 0 else [{"call": "tool.loop", "args": {"calls": [step, area, area]}}]
        tasks = [{"question": "Compute this fabricated damaged area.", "tools": [{"call": seg}],
                  "trajectory": trajectory, "final_answer": {"area": 1.8},
                  "eval_spec": {"area": "scalar_continuous", "debug": "ignore"},
                  "answer_format": {"area": "square metres"},
                  "task_category": "Synthetic assessment", "task_category_code": "T1" if idx < 3 else "T2"}]
        if idx == 0:
            tasks.append({**tasks[0], "trajectory": [area]})
        samples.append({"sample_id": sample_id, "input_data": {
            "pre_image": {"image_path": "synthetic/pre.tif", "modality": "optical", "pixel_size_m": 0.3},
            "post_image": {"image_path": "synthetic/sar.tif" if sar else "synthetic/post.png",
                           "modality": "sar" if sar else "optical"},
            "osm": {"layers": [{"path": "synthetic/osm.geojson"}]}},
            "classes": {"roads": {"10": "a", "11": "b", "12": "c"}}, "tasks": tasks})
    for short, group in (("t1", samples[:3]), ("t2", samples[3:])):
        (root / "tasks" / f"{TASKS[short]}.json").write_text(
            json.dumps(group, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
    (root / "event_map.overrides.json").write_text(
        '{"synthetic_irregular":"synthetic_delta"}\n', encoding="utf-8", newline="\n")


def make_rasters(root: Path) -> None:
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.transform import from_origin

    root.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(20261121)
    pre = rng.integers(30, 210, (64, 64, 3), dtype=np.uint8)
    post = pre.copy()
    post[16:48, 16:48] //= 2
    sar = rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)
    mask = np.zeros((64, 64), dtype=np.uint8)
    mask[4:16, 4:18] = 1
    mask[20:34, 8:26] = 2
    mask[40:56, 36:56] = 3
    mask[8:12, 46:50] = 3
    bad = mask.copy()
    bad[0, 0] = 7
    arrays = {"pre_opt": pre, "post_opt": post, "post_sar": sar, "post_opt_48": post[:48, :48],
              "mask_0123": mask, "mask_zero": np.zeros_like(mask), "mask_bad_values": bad}
    for name, array in arrays.items():
        bands = array.transpose(2, 0, 1) if array.ndim == 3 else array[None]
        with rasterio.open(root / f"{name}.tif", "w", driver="GTiff", width=array.shape[1],
                           height=array.shape[0], count=len(bands), dtype="uint8", crs="EPSG:32628",
                           transform=from_origin(500000, 3100000, 0.3, 0.3)) as dst:
            dst.write(bands)
    for name, array in (("pre_opt", pre), ("post_opt", post), ("mask_0123", mask)):
        Image.fromarray(array).save(root / f"{name}.png")


def make_osm(path: Path) -> None:
    data = {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "features": [{"type": "Feature", "properties": {"amenity": "hospital", "name": f"Synthetic {i}"},
                          "geometry": {"type": "Point", "coordinates": [-15 + i * 0.001, 28 + i * 0.001]}}
                         for i in range(3)]}
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")


def make_pre_guard_replay(path: Path) -> None:
    """Explicitly fabricated correct chains; never sourced from real trajectories."""
    traces = []
    for sar in (False, True):
        calls = [
            {"tool": "seg_building_damage_opt_sar" if sar else "seg_building_damage",
             "args": {"pre_image_path": "pre_opt.tif", "post_image_path": "post_sar.tif" if sar else "post_opt.tif"}},
            {"tool": "ras_area", "args": {"mask_path": "@s0.mask_path", "classes": [3], "pixel_size_m": .3}},
            {"tool": "ras_vectorize", "args": {"mask_path": "@s0.mask_path", "classes": [3], "pixel_size_m": .3}},
            {"tool": "vec_connected_components", "args": {"vector_path": "@s2.vector_path"}},
            {"tool": "vec_buffer", "args": {"vector_path": "@s2.vector_path", "meter": 1.}},
        ]
        if sar:
            calls.append({"tool": "vec_intersect", "args": {"vector_a_path": "@s2.vector_path",
                          "vector_b_path": "@s2.vector_path", "pixel_size_m": .3}})
        traces.append({"modality": "sar" if sar else "optical", "calls": calls})
    path.write_text(json.dumps({"synthetic": True, "traces": traces}, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def make_rgold_cases(path: Path) -> None:
    """Fabricated provenance/counter cases. Gold numbers deliberately differ from FakeBridge."""
    import copy

    seg = {"call": "seg.building_damage", "args": {"pre_image_path": "pre_opt.tif", "post_image_path": "post_opt.tif"},
           "obs": {"mask_path": "/fabricated/output/mask.tif", "classes": {"1": "intact", "2": "partially damaged", "3": "totally destroyed"}}}
    area = {"call": "ras.area", "args": {"mask_path": "/fabricated/output/mask.tif", "classes": [3], "pixel_size_m": .3},
            "obs": {"tool": "ras.area", "area_m2": 100.}}
    def task(index):
        return {"trajectory": [copy.deepcopy(seg), {"call": "tool.loop", "args": {"calls": [copy.deepcopy(area)]}},
                    {"call": "calc.div", "args": {"a": f"<area_m2> from trajectory[{index}].obs", "b": 2},
                     "obs": [{"type": "text", "text": '{"tool":"calc.div","ratio":50.0}'}]}],
                "final_answer": {"area": 100., "ratio": 50., "missing": 98765.}}
    wrapped, expanded, unresolved = task(2), task(1), task(99)
    ambiguous = task(2)
    other = copy.deepcopy(area)
    other["args"]["classes"] = [2]
    other["obs"]["area_m2"] = 200.
    ambiguous["trajectory"].insert(2, other)
    siblings = task(1)
    siblings["trajectory"][1] = {"call": "tool.loop", "args": {"loop_over": []}}
    siblings["trajectory"].insert(2, copy.deepcopy(area))
    mixed = task(2)
    mixed["trajectory"].insert(2, copy.deepcopy(area))
    path.write_text(json.dumps({"synthetic": True, "wrapped": wrapped, "expanded": expanded,
        "unresolved": unresolved, "ambiguous": ambiguous, "siblings": siblings, "mixed": mixed}, indent=2) + "\n",
        encoding="utf-8", newline="\n")


def make_fault_tasks(path: Path) -> None:
    """Ten public development questions, five distinct class queries per modality."""
    from ddagent.hashing import canonical_json, sha256_text

    tasks = []
    for modality in ("optical", "sar"):
        for i, classes in enumerate(([1], [2], [3], [1, 2], [2, 3])):
            sample = f"fabricated_{modality}_{i}"
            task = {"schema_version": "1.0", "task_id": sample + "_task0", "sample_id": sample,
                "event_id": "fabricated", "split": "dev", "task_category": "synthetic area",
                "task_category_code": "T1", "question": f"Estimate synthetic area of classes {classes}.",
                "answer_fields": {"area": "scalar_continuous"}, "answer_format": {},
                "metadata": {"synthetic": True, "input_data": {}, "classes": {
                    "1": "intact", "2": "partially damaged", "3": "totally destroyed"}},
                "input_handles": {}, "source_sha256": sha256_text(sample)}
            for role, name in (("pre_image", "pre_opt.tif"), ("post_image", "post_sar.tif" if modality == "sar"
                                                                       else "post_opt.tif"), ("osm", "osm.geojson")):
                handle = f"@in.{role}.image_path"
                task["metadata"]["input_data"][role] = {
                    "image_path": handle, "modality": modality if role == "post_image" else "optical",
                    "pixel_size_m": .3, "timestamp": "2026-01-01T00:00:00Z" if role == "pre_image"
                                                       else "2026-02-01T00:00:00Z"}
                task["input_handles"][handle] = {"keypath": [role, "image_path"], "rel_path": name,
                    "role": "vector_layer" if role == "osm" else role}
            tasks.append(task)
    path.write_text(canonical_json({"synthetic": True, "tasks": tasks}) + "\n", encoding="utf-8", newline="\n")


def make_inventory_shapes(path: Path) -> None:
    """Fabricated source-documented loop templates and terminal reductions."""
    cases = {
        "nested_alias": [{"call": "tool.loop", "args": {"loop_over": [{}, {}], "calls": [
            {"tool": "seg.building_damage", "args": {}},
            {"tool": "ras.area", "args": {}}, {"call": "ras.area", "args": {}}]}},
            {"call": "tool.reduce", "args": {"values": [], "field": "synthetic_value", "mode": "mean"}}],
        "middle_reduction": [{"call": "calc.div", "args": {"a": 8, "b": 2}},
            {"call": "tool.reduce", "args": {"values": "<results> from trajectory[0].obs", "field": "value"}},
            {"call": "calc.div", "args": {"a": 8, "b": 2}}],
    }
    path.write_text(json.dumps({"synthetic": True, "cases": cases}, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def make_cpu_scalar_cases(path: Path) -> None:
    """Synthetic arithmetic and transport inputs; no real question identities."""
    cases = [
        {"tool": "calc.add", "args": {"a": 1.5, "b": 2}, "key": "sum", "value": 3.5},
        {"tool": "calc.mul", "args": {"a": -2, "b": 3}, "key": "product", "value": -6.0},
        {"tool": "calc.sub", "args": {"a": 2, "b": 8}, "key": "difference", "value": -6.0},
        {"tool": "calc.diff", "args": {"a": 2, "b": 8}, "key": "diff", "value": 6.0},
        {"tool": "calc.greater_than", "args": {"a": 2, "b": 3}, "key": "value", "value": 0},
        {"tool": "calc.volume", "args": {"area_m2": 2.5, "depth_m": 1.2}, "key": "volume_m3", "value": 3.0},
        {"tool": "logi.truck_trips", "args": {"volume_m3": 10, "capacity_m3": 3}, "key": "trips_required", "value": 4},
    ]
    edge_cases = [
        {"tool": "calc.add", "args": {"a": "invalid", "b": 2}},
        {"tool": "calc.volume", "args": {"area_m2": 2, "depth_m": None}},
        {"tool": "logi.truck_trips", "args": {"volume_m3": 10, "capacity_m3": 0}},
        {"tool": "logi.truck_trips", "args": {"volume_m3": 10, "capacity_m3": -1}},
        {"tool": "calc.mul", "args": {"a": 1e308, "b": 1e308}},
    ]
    path.write_text(json.dumps({"synthetic": True, "cases": cases, "edge_cases": edge_cases},
                              sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")


def make_scalar_provenance_cases(path: Path) -> None:
    """Public role declarations and invalid expressions, entirely fabricated."""
    payload = {"synthetic": True, "scalar_constants": {
        "depth": {"role": "depth_m", "value": 1.25},
        "capacity": {"role": "capacity_m3", "value": 4.0},
        "limit": {"role": "threshold", "value": 1000.0}},
        "invalid_sources": ["@s99.area_m2", "@s1.missing", "@s0.mask_path", "@s1.classes",
                            "@s1.area_m2.extra", "@public.depth", "@public.missing", "@s-1.area_m2"]}
    path.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")


def make_chart_cases(path: Path) -> None:
    """Fabricated chart records, including native empty and error behavior."""
    cases = [
        {"name": "nested", "args": {"values": [{"name": "north", "metrics": {"score": 2.346}, "rank": 2},
            {"name": "south", "metrics": {"score": 1.234}, "rank": 1}], "value_field": "metrics.score",
            "label_field": "name", "sort_by": "rank", "round_digits": 2, "top_k": 1}, "data": {"north": 2.35}},
        {"name": "dict", "args": {"values": {"north": {"area": 5}, "south": {"area": 2}}, "value_field": "area"},
         "data": {"north": 5., "south": 2.}},
        {"name": "scalar_mapping", "args": {"values": {"north": 5, "south": 0}, "value_field": "value"},
         "data": {"north": 5., "south": 0.}},
        {"name": "duplicates", "args": {"values": [{"name": "x", "v": 1}, {"name": "x", "v": 2}],
         "value_field": "v", "label_field": "name"}, "data": {"x": 1., "x (2)": 2.}},
        {"name": "template", "args": {"values": [{"item": {"row": 2, "col": 3}, "v": 4}],
         "value_field": "v", "label_template": "r{item.row}c{item.col}"}, "data": {"r2c3": 4.}},
        {"name": "empty", "args": {"values": [], "value_field": "v", "sort_by": None, "top_k": None,
         "round_digits": None}, "data": {}},
        {"name": "missing", "args": {"values": [{"label": "empty"}], "value_field": "v"}, "data": {}},
        {"name": "negative_top_k", "args": {"values": [{"v": 1}], "value_field": "v", "top_k": -1}, "data": {}},
        {"name": "fallback", "args": {"values": [{"item": {"index": 2}, "v": 3}], "value_field": "v",
         "fallback_label_field": "item.index", "fallback_label_prefix": "zone"}, "data": {"zone2": 3.}},
        {"name": "bad_numeric", "args": {"values": [{"v": "bad"}], "value_field": "v"}, "stub": True},
    ]
    path.write_text(json.dumps({"synthetic": True, "cases": cases}, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def make_spatial_stats_cases(path: Path) -> None:
    """Two fabricated rectangles, empty input, CRS and nullable metadata."""
    features = []
    for index, (left, width, pixels) in enumerate(((0, 2, 4), (5, 1, 1)), start=1):
        features.append({"type": "Feature", "properties": {"id": index, "class": 3, "pixel_count": pixels},
            "geometry": {"type": "Polygon", "coordinates": [[[left, 0], [left+width, 0],
                [left+width, width], [left, width], [left, 0]]]}})
    base = {"type": "FeatureCollection", "features": features}
    cases = [
        {"name": "pixel", "vector": base, "args": {"pixel_size_m": .5, "topk": 2},
         "max_area_m2": 1., "total_polygons": 2, "selected": 2, "max_pixel_count": 4},
        {"name": "world", "vector": {**base, "crs": {"type": "name", "properties": {"name": "EPSG:32628"}}},
         "args": {"topk": 1}, "max_area_m2": 4., "total_polygons": 2, "selected": 1, "max_pixel_count": 4},
        {"name": "empty", "vector": {"type": "FeatureCollection", "features": []},
         "args": {}, "max_area_m2": 0., "total_polygons": 0, "selected": 0, "max_pixel_count": 0},
        {"name": "missing_pixel_metadata", "vector": {"type": "FeatureCollection", "features": [
            {**features[0], "properties": {"id": 1, "class": 3}}]}, "args": {"pixel_size_m": .5},
         "max_area_m2": 1., "total_polygons": 1, "selected": 1, "max_pixel_count": None},
        {"name": "zero_topk", "vector": base, "args": {"pixel_size_m": .5, "topk": 0}, "stub": True},
        {"name": "missing_file_native_empty", "vector": None, "args": {}, "max_area_m2": 0.,
         "total_polygons": 0, "selected": 0, "max_pixel_count": 0},
    ]
    path.write_text(json.dumps({"synthetic": True, "cases": cases}, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


if __name__ == "__main__":
    import sys

    if "--faults-only" in sys.argv:
        make_fault_tasks(Path(__file__).with_name("fault_tasks.json"))
        raise SystemExit(0)
    Path(__file__).with_name("contracts.json").write_text(
        json.dumps(contract_examples(), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n",
    )
    write_fake_dora_tools()
    make_data_root(Path(__file__).with_name("mini_dora"))
    make_rasters(Path(__file__).with_name("rasters"))
    make_osm(Path(__file__).with_name("osm_hospitals.geojson"))
    make_pre_guard_replay(Path(__file__).with_name("mini_dora") / "preguard_replay.json")
    make_rgold_cases(Path(__file__).with_name("rgold_cases.json"))
    make_fault_tasks(Path(__file__).with_name("fault_tasks.json"))
    make_inventory_shapes(Path(__file__).with_name("inventory_shapes.json"))
    make_cpu_scalar_cases(Path(__file__).with_name("cpu_scalar_cases.json"))
    make_scalar_provenance_cases(Path(__file__).with_name("scalar_provenance_cases.json"))
    make_chart_cases(Path(__file__).with_name("chart_cases.json"))
    make_spatial_stats_cases(Path(__file__).with_name("spatial_stats_cases.json"))
