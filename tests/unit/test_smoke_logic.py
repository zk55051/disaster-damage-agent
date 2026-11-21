"""Entire smoke uses generated mini_dora in disposable roots; no real gold."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import rasterio
import yaml
from rasterio.transform import from_origin

from ddagent.data.roots import build_public_root
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.pipelines.smoke import load_case, map_numbers, run_smoke, stage1_gates

REPO = Path(__file__).resolve().parents[2]
TASK = "synthetic_alpha_01_task0"


class NoGPU:
    pids = []

    def __init__(self, gpu_index, pid):
        self.pids.append(pid)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    @property
    def result(self):
        return {"peak_vram_mb": None, "vram_baseline_mb": None, "peak_rss_mb": 12,
                "samples": [], "errors": ["synthetic sampler, GPU unmeasured"], "gpu_total_mb": None}


@pytest.fixture
def smoke_project(synthetic_project, mini_data, tmp_path):
    root = synthetic_project
    shutil.copyfile(REPO / "configs/tool_contracts.json", root / "configs/tool_contracts.json")
    config = root / "configs/paths.yaml"
    paths = yaml.safe_load(config.read_text(encoding="utf-8"))
    build_public_root(mini_data, paths["data_public"])
    split = {"dev_task_ids": [TASK], "test_task_ids_all": ["synthetic_beta_01_task0"],
             "dev_events": ["synthetic_alpha"], "test_events": ["synthetic_beta"]}
    (root / "configs/event_split.json").write_text(json.dumps(split), encoding="utf-8")
    return root


async def smoke(root, *, fault=None, bridge_type=FakeBridge, runs=5, **kwargs):
    bridge = bridge_type(root / "bridge", fault)
    return await run_smoke(root, TASK, bridge=bridge, runs=runs, sampler_factory=NoGPU, **kwargs)


def edit_task(root, edit):
    config = yaml.safe_load((root / "configs/paths.yaml").read_text(encoding="utf-8"))
    path = Path(config["data_full"]) / "tasks/t1_perception_and_assessment.json"
    samples = json.loads(path.read_text(encoding="utf-8"))
    edit(samples[0]["tasks"][0])
    path.write_text(json.dumps(samples), encoding="utf-8")


@pytest.mark.anyio
async def test_all_success_report_files_hashes_numbers_and_no_gpu_claim(smoke_project):
    report = await smoke(smoke_project)
    assert report["synthetic"] and report["summary"]["all_ok"]
    assert report["summary"]["successes"] == 5 and report["summary"]["failures"] == 0
    assert report["summary"]["hashes_identical"] and not report["stage1_pass"]
    assert report["gates"]["1"]["status"] == "unverified"
    assert report["gates"]["3"]["demo_warm_e2e_180s"] is None
    assert len({r["session_dir_id"] for r in report["runs"]}) == 5
    assert len({r["mask_path"] for r in report["runs"]}) == 5
    assert [r["cold_start"] for r in report["runs"]] == [True, False, False, False, False]
    assert report["summary"]["warm_runtime_s_median"] is not None
    assert all(Path(r["mask_path"]).is_file() and r["mask_valid"] for r in report["runs"])
    number = report["numbers"]["area"]
    assert number["gold"] == 1.8 and number["pred"] == pytest.approx(92.16)
    assert number["abs_err"] == pytest.approx(90.36)
    assert number["rel_err"] == pytest.approx(50.2) and not number["official_pass"]
    assert number["mapping"] == {"gold_step": 1, "key_path": ["area_m2"]}
    saved = json.loads((smoke_project / "artifacts/day1_report.json").read_text(encoding="utf-8"))
    assert saved == report
    assert report["env"]["partial"] and report["env"]["cuda"] is None and report["env"]["checkpoints"] == {}


@pytest.mark.anyio
@pytest.mark.parametrize("fault,oom,stub", [
    ({"stub": "CUDA out of memory"}, True, True),
    ({"stub": "synthetic failure"}, False, True),
    ({"error_key": "bad backend"}, False, False),
    ({"missing_input_note": True}, False, False),
    ({"no_output_file": True}, False, False),
    ({"crash": True}, False, False),
    ({"slow": .2}, False, False),
])
async def test_all_failures_are_retained(smoke_project, fault, oom, stub):
    report = await smoke(smoke_project, fault=fault, runs=2, timeout_s=.1 if "slow" in fault else 10)
    assert len(report["runs"]) == 2
    assert report["summary"]["failures"] == 2 and not report["summary"]["all_ok"]
    assert all(run["error"] and run["stub"] == stub and run["oom"] == oom for run in report["runs"])
    assert not report["stage1_pass"] and report["gates"]["1"]["status"] == "fail"
    assert report["summary"]["warm_runtime_s_median"] is None
    assert report["numbers"]["area"]["pred"] is None and report["replay"] == []


@pytest.mark.anyio
async def test_mixed_failures_do_not_disappear_from_all_ok(smoke_project):
    count = 0
    def hooks(tool, args, session):
        nonlocal count
        if tool.startswith("seg."):
            count += 1
            return {"stub": "out of memory"} if count == 2 else {}
        return {}
    report = await smoke(smoke_project, fault=hooks)
    assert report["summary"]["successes"] == 4 and report["summary"]["failures"] == 1
    assert not report["summary"]["all_ok"] and report["gates"]["1"]["status"] == "fail"
    assert report["numbers"]["area"]["pred"] is not None


@pytest.mark.anyio
@pytest.mark.parametrize("problem", ["value", "dtype", "shape", "crs", "transform", "outside", "missing_key"])
async def test_bad_mask_and_georeference(smoke_project, problem):
    class Bad(FakeBridge):
        def _segment(self, tool, args, directory):
            result = super()._segment(tool, args, directory)
            if problem == "missing_key":
                result.pop("mask_path")
                return result
            path = Path(result["mask_path"])
            if problem == "outside":
                result["mask_path"] = args["pre_image_path"]
                return result
            with rasterio.open(path) as src:
                profile, array = src.profile, src.read(1)
            if problem == "value":
                array[0, 0] = 7
            elif problem == "dtype":
                array = array.astype(np.uint16)
                profile["dtype"] = "uint16"
            elif problem == "shape":
                array = array[:32, :32]
                profile.update(height=32, width=32)
            elif problem == "crs":
                profile["crs"] = "EPSG:4326"
            elif problem == "transform":
                profile["transform"] = from_origin(500, 600, 1, 1)
            with rasterio.open(path, "w", **profile) as dst:
                dst.write(array, 1)
            return result
    report = await smoke(smoke_project, bridge_type=Bad, runs=1)
    assert report["runs"][0]["error"] and not report["summary"]["all_ok"]
    assert report["runs"][0]["mask_sha256"] is None


@pytest.mark.anyio
async def test_hash_mismatch_pixel_difference_and_png_grid(smoke_project):
    class Different(FakeBridge):
        count = 0
        def _segment(self, tool, args, directory):
            self.count += 1
            result = super()._segment(tool, args, directory)
            if self.count == 2:
                with rasterio.open(result["mask_path"], "r+") as dst:
                    array = dst.read(1)
                    array[0, 0] = (int(array[0, 0]) + 1) % 4
                    dst.write(array, 1)
            return result
    report = await smoke(smoke_project, bridge_type=Different, runs=2)
    assert report["summary"]["all_ok"] and not report["summary"]["hashes_identical"]
    assert report["runs"][1]["pixel_difference_rate"] == 1 / 4096
    edit_task(smoke_project, lambda t: t["trajectory"][0].update(call="seg.building_damage_opt_sar"))
    report = await smoke(smoke_project, runs=1)
    run = report["runs"][0]
    assert run["mask_path"].endswith(".png") and run["grid"]["source"].endswith("pre.tif")
    assert not run["grid"]["file_georeferenced"] and run["grid"]["crs"] == "EPSG:32628"


@pytest.mark.anyio
async def test_simple_chain_new_outputs_last_mapping_and_unsupported(smoke_project):
    def edit(task):
        task["trajectory"] += [
            {"call": "ras.vectorize", "args": {"mask_path": "synthetic/mask.tif", "classes": [3], "pixel_size_m": .3},
             "obs": {"vector_path": "old/vector.geojson", "count": 4}},
            {"call": "vec.connected_components", "args": {"vector_path": "old/vector.geojson"}, "obs": {"count": 4}}]
        task["final_answer"]["count"] = 4
        task["final_answer"]["unmapped"] = 123456
    edit_task(smoke_project, edit)
    report = await smoke(smoke_project, runs=1)
    assert report["summary"]["all_ok"]
    assert report["numbers"]["count"]["mapping"]["gold_step"] == 3
    assert report["numbers"]["count"]["official_pass"]
    assert report["numbers"]["unmapped"]["status"] == "unmapped"
    area, vector, count = report["replay"]
    assert area["args"]["mask_path"] == vector["args"]["mask_path"] == report["runs"][0]["mask_path"]
    assert count["args"]["vector_path"] == vector["parsed"]["vector_path"]
    assert "old/" not in count["args"]["vector_path"]
    edit_task(smoke_project, lambda t: t["trajectory"].insert(2, {"call": "calc.div", "args": {}, "obs": {}}))
    report = await smoke(smoke_project, runs=1)
    assert len(report["replay"]) == 2 and report["replay"][-1]["unsupported"]
    assert not report["summary"]["all_ok"]
    assert report["numbers"]["count"]["pred"] is None


def test_mapping_gold_zero_nested_values_last_hit_and_official_tolerance():
    task = {"final_answer": {"zero": 0, "nested": {"a": 2}, "unmapped": 99, "edge": 10}}
    steps = [{"obs": {"zero": 0, "n": {"a": 2}, "edge": 10}}, {"obs": {"again": 0}}]
    outputs = {0: {"zero": 100, "n": {"a": 3}, "edge": 13}, 1: {"again": .5}}
    result = map_numbers(task, steps, outputs)
    assert result["zero"]["pred"] == .5 and result["zero"]["rel_err"] is None
    assert result["zero"]["official_pass"] and result["zero"]["mapping"]["gold_step"] == 1
    assert result["nested"]["pred"] == {"a": 3} and result["unmapped"]["pred"] is None
    assert result["edge"]["official_pass"]
    outputs[0]["edge"] = 13.00001
    assert not map_numbers(task, steps, outputs)["edge"]["official_pass"]


def test_split_rejection_before_gold_and_images_prefix(smoke_project, monkeypatch):
    import ddagent.data.gold as gold
    from ddagent.pipelines.smoke import _input_path
    monkeypatch.setattr(gold, "iter_gold_tasks", lambda *a: (_ for _ in ()).throw(AssertionError("gold touched")))
    for task_id in ("synthetic_beta_01_task0", "unknown_task0", "../x_task0"):
        with pytest.raises(ValueError, match="development"):
            load_case(smoke_project, task_id)
    monkeypatch.undo()
    paths, _, _, _, _ = load_case(smoke_project, TASK)
    assert Path(_input_path(paths.data_public, "synthetic/pre.tif")) == paths.data_public / "images/synthetic/pre.tif"
    nested = paths.data_public / "images/images"
    nested.mkdir()
    shutil.copyfile(paths.data_public / "images/synthetic/pre.tif", nested / "pre.tif")
    assert Path(_input_path(paths.data_public, "images/pre.tif")) == nested / "pre.tif"
    with pytest.raises(ValueError):
        _input_path(paths.data_public, "../tasks/a.json")


def test_gates_five_runs_missing_resources_hard_limit_and_no_demo_claim():
    run = {"error": None, "mask_valid": True, "mask_sha256": "same", "peak_vram_mb": 10000,
           "gpu_total_mb": 16384, "gpu_execution": True, "runtime_s": 1, "transport_error": None}
    assert stage1_gates([run] * 4, False)["1"]["status"] == "unverified"
    assert stage1_gates([run] * 5, False)["1"]["status"] == "pass"
    assert stage1_gates([run] * 5, True)["1"]["status"] == "unverified"
    assert stage1_gates([{**run, "peak_vram_mb": None}] * 5, False)["1"]["status"] == "unverified"
    assert stage1_gates([{**run, "gpu_total_mb": 8192}] * 5, False)["1"]["status"] == "unverified"
    assert stage1_gates([{**run, "peak_vram_mb": 14 * 1024}] * 5, False)["1"]["status"] == "fail"
    assert stage1_gates([run] * 5, False)["3"]["status"] == "unverified"
    assert stage1_gates([{**run, "runtime_s": 241}] * 5, False)["3"]["status"] == "fail"
    assert stage1_gates([{**run, "runtime_s": None}] * 5, False)["3"]["status"] == "fail"


def test_simple_chain_paths_do_not_guess_unresolved_q004():
    from ddagent.pipelines.smoke import _replay_args
    step = {"call": "ras.area", "args": {"mask_path": "<mask_path> from trajectory[999].obs",
                                          "pixel_size_m": .3, "classes": [3]}}
    assert _replay_args(step, {}, {}, "new/mask.tif", None)["mask_path"] == "new/mask.tif"
    step["args"]["pixel_size_m"] = "<gsd> from trajectory[1].obs"
    with pytest.raises(ValueError, match="Q-004"):
        _replay_args(step, {}, {}, "new/mask.tif", None)


@pytest.mark.anyio
async def test_cli_options_and_actual_synthetic_report(smoke_project, monkeypatch, capsys):
    import ddagent.pipelines.smoke as module
    from ddagent.cli import main
    actual = module.run_smoke
    async def offline(*args, **kwargs):
        kwargs.update(bridge=FakeBridge(smoke_project / "cli_bridge"), sampler_factory=NoGPU)
        return await actual(*args, **kwargs)
    # CLI owns its AnyIO loop, so run main in a worker below.
    monkeypatch.setattr(module, "run_smoke", offline)
    monkeypatch.chdir(smoke_project)
    import anyio
    result = await anyio.to_thread.run_sync(lambda: main(["smoke", "perception", "--task-id", TASK,
        "--runs", "2", "--mode", "per_call", "--out", "artifacts/custom.json"]))
    assert result == 0 and (smoke_project / "artifacts/custom.json").is_file()
    assert '"stage1_pass":false' in capsys.readouterr().out
