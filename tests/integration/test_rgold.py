"""Evaluation-only replay on fabricated gold, public resources and FakeBridge."""

import copy
import json
import os
from pathlib import Path

import pytest
import yaml

from ddagent.data.roots import MARKER, build_public_root, verify_public_root
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.gateway.cache import PerceptionCache
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.pipelines.rgold import (
    ReplayResolutionError,
    Resolver,
    diagnose,
    map_answer,
    observation,
    run_rgold,
    steps_of,
)
from ddagent.schemas.public_task import PublicTask
from ddagent.schemas.replay import ReplayRecord

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/rgold_cases.json"
pytestmark = pytest.mark.anyio


def cases():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def setup(c, name="wrapped"):
    root = c.paths.runs_root.parent
    tasks = c.paths.data_full / "tasks"
    tasks.mkdir(parents=True)
    task = cases()[name]
    (tasks / "t1_perception_and_assessment.json").write_text(
        json.dumps([{"sample_id": "synthetic_0", "tasks": [task]}]), encoding="utf-8")
    manifest = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    public = json.loads(manifest.read_text(encoding="utf-8"))
    public["answer_fields"] = {"area": "scalar_continuous", "ratio": "scalar_continuous", "missing": "scalar_continuous"}
    manifest.write_text(json.dumps(public), encoding="utf-8")
    c.paths.event_split.write_text(json.dumps({"dev_events": ["synthetic"], "test_events": [],
        "dev_task_ids": ["synthetic_0_task0"], "test_task_ids": [], "test_task_ids_all": []}), encoding="utf-8")
    checkpoint = root / "resources/checkpoints/seg_building_damage.safetensors"
    checkpoint.write_bytes(b"fabricated T13 test checkpoint; never a model")
    build_public_root(root / "resources", root / "replay_public")
    paths = yaml.safe_load((root / "paths.yaml").read_text(encoding="utf-8"))
    paths["data_public"] = str(root / "replay_public")
    (root / "paths.yaml").write_text(yaml.safe_dump(paths), encoding="utf-8")
    return root


async def execute(root, run="synthetic-rgold", **updates):
    return await run_rgold("dev", run, True, project_root=ROOT, paths_config=root / "paths.yaml",
        gateway_config=root / "gateway.yaml", bridge_factory=lambda paths: FakeBridge(paths.bridge_tmp), **updates)


def get_replay(root, run):
    directory = root / "eval_root/rgold_runs" / run / "synthetic_0_task0/a1"
    return ReplayRecord.model_validate_json((directory / "replay_record.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name,mode,status", [("wrapped", "wrapped", "unique"), ("expanded", "expanded", "unique"),
                                           ("siblings", "expanded", "unique"),
                                           ("unresolved", None, "unresolved"), ("ambiguous", None, "ambiguous"),
                                           ("mixed", None, "structural_ambiguity")])
async def test_diagnosis_both_counters_and_structures(name, mode, status):
    report = diagnose({"fabricated": cases()[name]})
    assert report["selected"] == mode and report["status"] == status


async def test_replay_true_output_provenance_cache_and_zero_shadow(gateway_case, monkeypatch):
    c = gateway_case
    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    root = setup(c)
    summary = await execute(root)
    assert summary["completed"] and summary["warm_cache_complete"]
    assert summary["n_tasks"] == summary["n_succeeded"] == summary["cache_new_entries"] == 1
    assert summary["cache_hits"] == 0 and summary["n_unmapped_fields"] == 1
    assert summary["cache_verified_calls"] == summary["perception_calls"] == 1
    assert len(summary["cache_receipt_sha256"]) == 1
    result = get_replay(root, "synthetic-rgold")
    assert result.group == "RGOLD" and result.client == "rgold" and result.profile == "replay"
    assert result.final.submitted_by == "fallback" and result.final.answer["missing"] is None
    assert result.final.answer["area"] == pytest.approx(92.16) and result.final.answer["ratio"] == pytest.approx(46.08)
    assert result.final.answer["area"] != 100  # Fabricated gold obs is never substituted for executed output.
    report = json.loads((root / "artifacts/rgold_dev_shadow_report.json").read_text(encoding="utf-8"))
    assert report["gate_passed"] and all(n == 0 for n in report["counts"].values())
    missing = json.loads((root / "artifacts/rgold_synthetic-rgold_unmapped.json").read_text(encoding="utf-8"))
    assert missing == [{"task_id": "synthetic_0_task0", "field": "missing", "reason": "unmapped"}]
    # Own tree only; no Agent gateway sessions or gold files reach the bridge.
    assert list(c.paths.runs_root.iterdir()) == []
    assert not (root / "replay_public/tasks").exists()
    serialized = json.dumps(summary)
    assert "trajectory" not in serialized and "final_answer" not in serialized and "92.16" not in serialized
    second = await execute(root, run="synthetic-rgold-hit")
    assert second["cache_hits"] == 1 and second["cache_new_entries"] == 0 and second["warm_cache_complete"]
    assert second["cache_receipt_sha256"] == summary["cache_receipt_sha256"]
    from ddagent.config import load_paths
    cache = PerceptionCache(load_paths(root / "paths.yaml"), c.contracts, dora_root=ROOT / "third_party/DORA")
    assert cache.verify_warm_summary(second)
    image = root / "replay_public/images/post_opt.tif"
    original = image.read_bytes()
    original_stat = image.stat()
    marker = root / "replay_public" / MARKER
    original_marker = marker.read_bytes()
    image.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    os.utime(image, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    assert not cache.verify_warm_summary(second)
    image.write_bytes(original)
    os.utime(image, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    image.write_bytes(b"changed synthetic resource")
    assert not cache.verify_warm_summary(second)
    # Rebuilding the marker makes the changed resource root self-consistent;
    # it must still disagree with the OLD warming summary's bound identity.
    document = json.loads(original_marker)
    for item in document["manifest"]:
        if item["path"] == "images/post_opt.tif":
            item.update(sha256=sha256_file_uncached(image), size=image.stat().st_size)
    document["manifest_sha256"] = sha256_text(canonical_json(document["manifest"]))
    marker.write_text(json.dumps(document), encoding="utf-8")
    assert verify_public_root(root / "replay_public")
    assert not cache.verify_warm_summary(second)
    image.write_bytes(original)
    marker.write_bytes(original_marker)
    assert cache.verify_warm_summary(second)
    key = next(iter(second["cache_receipt_sha256"]))
    receipt = json.loads((root / "cache_root" / key / "receipt.json").read_text(encoding="utf-8"))
    cached_mask = root / "cache_root" / key / receipt["files"]["mask_path"]["filename"]
    cached_mask.write_bytes(b"tampered synthetic cache")
    assert not cache.verify_warm_summary(second)


@pytest.mark.parametrize("name", ["ambiguous", "unresolved", "mixed"])
async def test_blocked_diagnosis_writes_report_without_starting_bridge(gateway_case, name):
    root = setup(gateway_case, name)
    report = await execute(root, diagnose_placeholders=True)
    assert report["selected"] is None
    with pytest.raises(ReplayResolutionError):
        await execute(root)
    assert not (root / "eval_root/rgold_runs").exists()


async def test_shadow_violations_fail_dev_gate_but_do_not_change_replay(gateway_case, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    c = gateway_case
    root = setup(c)
    source = c.paths.data_full / "tasks/t1_perception_and_assessment.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    data[0]["tasks"][0]["trajectory"][1]["args"]["calls"][0]["args"]["pixel_size_m"] = .8
    source.write_text(json.dumps(data), encoding="utf-8")
    summary = await execute(root)
    assert summary["completed"]
    report = json.loads((root / "artifacts/rgold_dev_shadow_report.json").read_text(encoding="utf-8"))
    assert report["counts"]["P6"] == 1 and not report["gate_passed"]
    assert get_replay(root, "synthetic-rgold").final.answer["area"] == pytest.approx(1024 * .8**2)


async def test_disabled_or_unavailable_cache_cannot_claim_warming(gateway_case, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    root = setup(gateway_case)
    config = yaml.safe_load((root / "gateway.yaml").read_text(encoding="utf-8"))
    config["cache"]["enabled"] = False
    (root / "gateway.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    summary = await execute(root)
    assert summary["completed"] and not summary["warm_cache_complete"] and summary["cache_new_entries"] == 0


async def test_test_diagnosis_rejected_before_any_config_or_gold(tmp_path):
    with pytest.raises(ValueError, match="development-only"):
        await run_rgold("test", "safe", False, project_root=tmp_path, diagnose_placeholders=True)


async def test_test_requires_stage1_before_gold_access(gateway_case, monkeypatch):
    import ddagent.pipelines.rgold as module
    c = gateway_case
    root = setup(c)
    def forbidden(*args):
        pytest.fail("gold access before prereg gate")
    monkeypatch.setattr(module, "iter_gold_tasks", forbidden)
    with pytest.raises(ValueError, match="stage 1"):
        await run_rgold("test", "safe", False, project_root=ROOT, paths_config=root / "paths.yaml",
                        gateway_config=root / "gateway.yaml")


async def test_internal_stage1_only_capability_never_granted_by_group(synthetic_project):
    import httpx
    from starlette.applications import Starlette

    from ddagent.agent.mcp_client import AdminClient, AdminError
    from ddagent.config import load_gateway
    from ddagent.gateway.admin import routes
    from ddagent.gateway.sessions import NewSession, SessionConflict, SessionStore
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.snapshot import project_paths
    from ddagent.prereg.verify import verify
    root = synthetic_project
    freeze(root, stage=1)
    paths = project_paths(root)
    build_public_root(paths.data_full, paths.data_public)
    assert verify(root, require_stage2=False)["ok"] and not verify(root)["ok"]
    config = load_gateway(ROOT / "configs/gateway.example.yaml")
    config.contracts = ROOT / "configs/tool_contracts.json"
    config.paths_config = root / "configs/paths.yaml"
    partition = json.loads(paths.event_split.read_text(encoding="utf-8"))
    request = NewSession(run_id="stage1", task_id=partition["test_task_ids"][0], group="RGOLD", client="rgold", split="test")
    public = SessionStore(config, paths, project_root=root)
    with pytest.raises(SessionConflict):
        await public.create(request)
    async with AdminClient("http://127.0.0.1", "synthetic",
            transport=httpx.ASGITransport(app=Starlette(routes=routes(public)))) as admin:
        with pytest.raises(AdminError) as refused:
            await admin.new_session(run_id=request.run_id, task_id=request.task_id,
                group="RGOLD", client="rgold", split="test")
        assert refused.value.status_code == 409
    isolated = SessionStore(config, paths, project_root=root, internal_replay=True)
    state, _ = await isolated.create(request)
    assert state.group == "RGOLD" and state.profile == "replay"
    # An internal evaluator still cannot use the weaker gate for a G group.
    with pytest.raises(SessionConflict):
        await isolated.create(request.model_copy(update={"run_id": "g0", "group": "G0", "client": "local_runner"}))


async def test_full_path_provenance_no_basename_or_future_guess(gateway_case):
    c = gateway_case
    task = PublicTask.model_validate_json((c.paths.public_tasks / "dev/synthetic_0_task0.json").read_text(encoding="utf-8"))
    steps = steps_of(cases()["wrapped"]["trajectory"])
    resolver = Resolver(task, c.paths.data_public, steps, "wrapped")
    assert resolver.resolve("pre_opt.tif", 0, path_parameter=True) == "@in.pre_image.image_path"
    for wrong in ("other/pre_opt.tif", "/unknown/pre_opt.tif", "/fabricated/output/mask.tif"):
        with pytest.raises(ReplayResolutionError):
            resolver.resolve(wrong, 1, path_parameter=True)
    resolver.record(0, {"mask_path": "@s9.mask_path"})
    assert resolver.resolve("/fabricated/output/mask.tif", 1, path_parameter=True) == "@s9.mask_path"
    resolver.add("/fabricated/output/mask.tif", "@s10.mask_path")
    with pytest.raises(ReplayResolutionError, match="ambiguous"):
        resolver.resolve("/fabricated/output/mask.tif", 1, path_parameter=True)


async def test_value_mapping_latest_nested_dict_and_missing_actual():
    task = {"trajectory": [{"call": "calc.div", "args": {}, "obs": {"nested": {"items": [{"x": 7}]}, "dict": {"a": 1}}},
                           {"call": "calc.div", "args": {}, "obs": {"nested": {"items": [{"x": 7}]}}}],
            "final_answer": {"a": 7, "dict": {"a": 1}, "no": 999}}
    steps = steps_of(task["trajectory"])
    actual = {0: {"nested": {"items": [{"x": 17}]}, "dict": {"a": 11}}, 1: {"nested": {"items": [{"x": 27}]}}}
    answer, refs, missing = map_answer(task, steps, actual, dict.fromkeys(task["final_answer"]), {0: 3, 1: 4})
    assert answer == {"a": 27, "dict": {"a": 11}, "no": None}
    assert refs["a"] == "@s4.nested.items.0.x" and missing == [{"field": "no", "reason": "unmapped"}]
    actual[1] = {}
    answer, _, missing = map_answer(task, steps, actual, {"a": "scalar_count"}, {0: 3, 1: 4})
    assert answer["a"] is None and missing[0]["reason"] == "missing_output_field"


async def test_repeated_real_calls_preserved_and_exact_text_envelope():
    step = {"call": "calc.div", "args": {"a": 1, "b": 2}, "obs": {"ratio": .5}}
    assert len(steps_of([step, copy.deepcopy(step)])) == 2
    assert observation([{"type": "text", "text": '{"ratio":0.5}'}]) == {"ratio": .5}
    ordinary = {"tool": "ordinary", "text": '{"must":"remain"}'}
    assert observation(ordinary) == ordinary
    extra = {"type": "text", "text": '{"must":"remain"}', "other": 1}
    assert observation(extra) == extra
    assert diagnose({"fabricated": {"trajectory": [step, copy.deepcopy(step)]}})["status"] == "equivalent"


async def test_nested_wrappers_and_mixed_expanded_body_are_distinct():
    task = copy.deepcopy(cases()["wrapped"])
    area = task["trajectory"][1]["args"]["calls"][0]
    task["trajectory"][1]["args"]["calls"] = [{"call": "tool.reduce", "args": {"calls": [area]}}]
    task["trajectory"][-1]["args"]["a"] = "<area_m2> from trajectory[3].obs"
    assert diagnose({"fabricated": task})["selected"] == "wrapped"
    assert [step.tool for step in steps_of(task["trajectory"])] == ["seg.building_damage", "ras.area", "calc.div"]
    task["trajectory"].insert(2, copy.deepcopy(area))
    assert diagnose({"fabricated": task})["status"] == "structural_ambiguity"
