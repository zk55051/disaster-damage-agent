"""F01–F10: actual gateway records, distinct public questions and paired controls."""

import asyncio
import copy
import json
from pathlib import Path

import pytest

from ddagent.agent.scripted import ScriptedLLM
from ddagent.data.io import read_json
from ddagent.eval.faults import collect_faults, official_score, summarize_faults, verify_row
from ddagent.eval.report import generate_report
from ddagent.eval.to_dora import convert_run
from ddagent.faults.resources import OwnedFiles, snapshot
from ddagent.faults.run_faults import fixture_inputs, prepare_runtime, run_faults, run_instance
from ddagent.faults.scenarios import SCENARIOS, mutate, public_plan
from ddagent.hashing import sha256_file_uncached
from ddagent.ledger import store as disk

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    tasks, resources = fixture_inputs(ROOT, tmp_path)
    return prepare_runtime(ROOT, tmp_path / "owned", tasks, resources)


@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_all_groups_five_distinct_questions_same_clean_sequence(tmp_path, scenario):
    document = await run_faults(ROOT, scenario, work_root=tmp_path / "work", output=tmp_path / "out" / "result.json")
    assert len(document["rows"]) == 15
    for group in ("G1", "G2", "G3"):
        rows = [r for r in document["rows"] if r["group"] == group]
        assert len({r["task_id"] for r in rows}) == 5
        assert len({canonical_question(r) for r in rows}) == 5
        for row in rows:
            assert row["expected_behavior_observed"] and row["detected"]
            assert row["control"]["public_plan"] == row["public_plan"]
            assert not row["control"]["false_interception"] and not row["control"]["skipped"]
            assert row["self_repaired"] is row["official_score"] is None
            verify_row(row)
            verify_row(row["control"])
            if scenario in {"F01", "F02", "F03"}:
                assert row["rejected"] and row["actual"]["status"] == "FAILED"
                assert row["actual"]["outputs"] == []
            elif group == "G1":
                assert row["shadow_detected"] and not row["handled"] and not row["intercepted"]
            elif scenario == "F04":
                assert row["rewritten"] and not row["rejected"]
                assert row["actual"]["resolved_args"]["pixel_size_m"] == .3
            else:
                assert row["rejected"] and not row["actual"]["executed"]
            if scenario == "F02":
                fs = row["filesystem"]
                assert fs["restored"] and fs["before"] == fs["after"] and not fs["during"]["exists"]
            if scenario == "F03":
                for diagnostic in (row, row["q2_companion"]):
                    fs = diagnostic["filesystem"]
                    assert fs["seeded"]["exists"] and fs["same_name_as_expected_output"]
                    assert fs["seeded"] == fs["after_call_before_restore"]
                    assert fs["restored"] and not fs["old_artifact_committed"]
                    assert diagnostic["actual"]["outputs"] == []
                assert row["q2_companion"]["actual"]["error"]["code"] == "E-16"
                assert row["q2_companion"]["expected_behavior_observed"]
    sources = []
    collected = collect_faults(tmp_path / "out", sources)
    summary = summarize_faults(collected)
    assert len(summary) == 3
    assert all(s["expected_behavior_recall"]["value"] == 1 and
               s["false_interception_rate"]["value"] == 0 and s["self_repair_rate"]["value"] is None
               for s in summary)


def canonical_question(row):
    task = read_json(Path(row["directory"]) / "public_task.json")
    return task["question"]


@pytest.mark.parametrize("repeat", [False, True])
async def test_prefilled_first_fault_really_precedes_llm_and_repetition_is_separate(runtime, repeat):
    await runtime.bridge.start()
    try:
        row = await run_instance(runtime, "fabricated_optical_0_task0", "F04", "G3", "prefilled-repeat" + str(repeat),
                                 mode="prefilled", repeat_fault=repeat)
    finally:
        await runtime.bridge.stop()
    directory = Path(row["directory"])
    prefix = read_json(directory / "prefilled_messages.json")
    requests = read_json(directory / "fault_llm_requests.json")
    assert requests[0]["messages"] == prefix
    assert json.loads(prefix[-1]["content"]) == row["actual"]["observation"]
    assert row["actual"]["llm_raw_args"]["pixel_size_m"] == .8
    assert row["repeated_same_error"] is repeat
    assert row["self_repaired"] is row["official_score"] is None
    replay = read_json(directory / "replay_record.json")
    assert replay["state"] == "closed" and replay["final"]["submitted_by"] == "agent"
    assert any(e["phase"] == "continuation" and e["response"]["tool"] == "task_submit_answer"
               for e in row["executions"])


@pytest.mark.parametrize("text,answer", [
    ("I cannot provide an answer.", None),
    ('<Answer>{"area": -123}</Answer>', {"area": -123}),
    ('<Answer>{"area": null}</Answer>', {"area": None}),
])
async def test_prefilled_noanswer_and_wronganswer_never_use_script_area(runtime, text, answer):
    llm = ScriptedLLM([text])
    await runtime.bridge.start()
    try:
        row = await run_instance(runtime, "fabricated_optical_0_task0", "F04", "G3", "text-answer",
                                 mode="prefilled", llm=llm)
    finally:
        await runtime.bridge.stop()
    replay = read_json(Path(row["directory"]) / "replay_record.json")
    submits = runtime.store.submits[row["session"]]
    assert len(llm.requests) == 1 and not any(e["phase"] == "continuation" for e in row["executions"])
    if answer is None:
        assert not submits and replay["state"] == "aborted" and replay["final"] is None
    else:
        assert len(submits) == 1 and submits[0].submitted_by == "fallback" and submits[0].answer == answer
        assert submits[0].verdict == "accepted_unverified"
    assert row["self_repaired"] is None


async def test_prefilled_real_model_tool_submission_and_full_history(runtime):
    def actual_submit(obs, messages):
        assert obs["tool"] == "ras_area" and obs["notes"][0]["check"] == "P6"
        token = json.loads(messages[-2]["tool_calls"][0]["function"]["arguments"])["session"]
        return ScriptedLLM.tool("task_submit_answer", {"session": token,
            "answer": {"area": obs["result"]["area_m2"]}, "evidence": {"area": f"@s{obs['step']}.area_m2"}},
            call_id="actual-model-submission")
    llm = ScriptedLLM([actual_submit])
    await runtime.bridge.start()
    try:
        row = await run_instance(runtime, "fabricated_optical_0_task0", "F04", "G3", "model-tool", mode="prefilled", llm=llm)
    finally:
        await runtime.bridge.stop()
    submits = runtime.store.submits[row["session"]]
    assert len(submits) == 1 and submits[0].submitted_by == "agent" and submits[0].verdict == "accepted"
    messages = read_json(Path(row["directory"]) / "fault_messages.json")
    assert messages[-1]["tool_call_id"] == "actual-model-submission"
    assert row["self_repaired"] is None


@pytest.mark.parametrize("gsd,repeated", [(.7, True), (.3, False)])
async def test_repeat_is_same_fault_semantics_with_different_gsd(runtime, gsd, repeated):
    def retry(obs, messages):
        payload = json.loads(messages[-2]["tool_calls"][0]["function"]["arguments"])
        payload["pixel_size_m"] = gsd
        return ScriptedLLM.tool("ras_area", payload)
    await runtime.bridge.start()
    try:
        row = await run_instance(runtime, "fabricated_optical_0_task0", "F04", "G3", "semantic-repeat",
                                 mode="prefilled", llm=ScriptedLLM([retry, "no answer"]))
    finally:
        await runtime.bridge.stop()
    assert row["repeated_same_error"] is repeated
    verify_row(row)


async def test_report_derived_fields_must_match_durable_execution(runtime):
    await runtime.bridge.start()
    try:
        row = await run_instance(runtime, "fabricated_optical_0_task0", "F04", "G3", "tamper-trace", mode="prefilled")
    finally:
        await runtime.bridge.stop()
    verify_row(row)
    for field, value in (("mode", "scripted"), ("clean", True), ("repeated_same_error", True),
                         ("executions", []), ("skipped", ["forged"]),
                         ("expected", {**row["expected"], "action": "reject"})):
        changed = {**row, field: value}
        with pytest.raises(ValueError):
            verify_row(changed)


@pytest.mark.parametrize("kind", ["hidden", "old_mask"])
@pytest.mark.parametrize("failure", ["exception", "cancel", "write"])
async def test_resource_restoration_hash_mtime_under_failure(tmp_path, monkeypatch, kind, failure):
    owned = OwnedFiles(tmp_path / "owned")
    target = owned.claim(owned.root / "resource.tif")
    target.write_bytes(b"original fabricated bytes")
    before, evidence = snapshot(target), {}
    original = disk.write_bytes
    def write(path, payload):
        if payload == b"old mask" and failure == "write":
            path.write_bytes(b"partial")
            raise OSError("injected disk write failure")
        return original(path, payload)
    monkeypatch.setattr(disk, "write_bytes", write)
    manager = owned.hidden(target, evidence) if kind == "hidden" else owned.old_mask(target, b"old mask", evidence)
    with pytest.raises((RuntimeError, OSError, asyncio.CancelledError)):
        with manager:
            if failure == "cancel":
                raise asyncio.CancelledError
            if failure == "write":
                raise OSError("caller persistence failure")
            raise RuntimeError("caller failure")
    assert evidence["restored"] and snapshot(target) == before
    assert not target.with_name(target.name + ".fault-backup").exists()


async def test_owned_paths_reject_external_unclaimed_and_junction(tmp_path, directory_alias):
    owned = OwnedFiles(tmp_path / "owned")
    outside = tmp_path / "outside"
    outside.mkdir()
    link = owned.root / "redirect"
    directory_alias(link, outside)
    for path in (outside / "x", link / "x", owned.root / "unclaimed"):
        with pytest.raises(ValueError):
            with owned.hidden(path, {}):
                pytest.fail("unowned mutation")


def scored_artifact(runtime, row, score=1.):
    out = convert_run(ROOT, row["run_id"], "dev", paths_config=runtime.config.paths_config, source="gateway")
    conversion = read_json(out / "conversion.json")
    rows = [{"sample_id": q.rsplit("_task", 1)[0], "task_idx": 0, "task_score": score, "field_scores": {"area": score},
             **dict.fromkeys(("t_any", "t_ord", "t_em", "par_acc", "eff"), 1.)} for q in conversion["task_ids"]]
    score_file = out / "official_resolved.json"
    disk.write_json(score_file, {"full": {"t1": {"tasks": rows}}})
    provenance = score_file.with_suffix(".provenance.json")
    disk.write_json(provenance, {"conversion_sha256": sha256_file_uncached(out / "conversion.json"),
                                 "official_sha256": sha256_file_uncached(score_file)})
    return out, conversion, provenance


@pytest.mark.parametrize("tamper", [None, "attempt", "source", "score_bytes", "conversion_bytes", "ledger_bytes"])
async def test_independent_score_requires_current_attempt_and_exact_conversion_sources(runtime, tamper):
    await runtime.bridge.start()
    try:
        row = await run_instance(runtime, "fabricated_optical_0_task0", "F04", "G3", "score-identity", mode="prefilled")
    finally:
        await runtime.bridge.stop()
    out, conversion, _ = scored_artifact(runtime, row)
    if tamper in {"attempt", "source"}:
        if tamper == "attempt":
            conversion["attempts"][row["task_id"]] = "a2"
        else:
            conversion["source"] = "rgold"
        disk.write_json(out / "conversion.json", conversion)
    elif tamper == "score_bytes":
        with (out / "official_resolved.json").open("a", encoding="utf-8") as f:
            f.write("\n")
    elif tamper == "conversion_bytes":
        benchmark = next((out / "dora_resolved").rglob("benchmark.jsonl"))
        with benchmark.open("a", encoding="utf-8") as f:
            f.write("\n")
    elif tamper == "ledger_bytes":
        with (Path(row["directory"]) / "calls.jsonl").open("a", encoding="utf-8") as f:
            f.write("\n")
    if tamper:
        with pytest.raises(ValueError):
            official_score(row, runtime.paths, [])
    else:
        assert official_score(row, runtime.paths, [])[0] == 1.


async def test_mutations_only_change_one_call_and_no_gold_inputs(runtime):
    for scenario, spec in SCENARIOS.items():
        task = next(t for t in read_json(ROOT / "tests/fixtures/fault_tasks.json")["tasks"]
                    if t["metadata"]["input_data"]["post_image"]["modality"] == ("sar" if scenario in {"F05", "F09"} else "optical"))
        plan = public_plan(task, scenario)
        original = copy.deepcopy(plan)
        changed = [mutate(plan, call, scenario) for call in plan["calls"]]
        assert plan == original
        assert sum(a != b for a, b in zip(changed, plan["calls"], strict=True)) == (0 if scenario in {"F01", "F02", "F03"} else 1)
        assert any(c["key"] == spec.target for c in plan["calls"])


@pytest.mark.parametrize("n,groups", [(4, ("G1",)), (5, ("G1", "G1")), (5, ("G0",)), (11, ("G3",))])
async def test_invalid_campaign_denominators_rejected(tmp_path, n, groups):
    with pytest.raises(ValueError):
        await run_faults(ROOT, "F04", n=n, groups=groups, work_root=tmp_path / "work", output=tmp_path / "result.json")


async def test_report_section_eleven_uses_actual_t15_interface_and_never_main_scores(tmp_path):
    output = tmp_path / "faults/F04.json"
    document = await run_faults(ROOT, "F04", groups=["G3"], mode="prefilled", continuation="scripted",
                                work_root=tmp_path / "work", output=output)
    paths_file = Path(document["rows"][0]["paths_config"])
    from ddagent.prereg.snapshot import project_paths

    paths = project_paths(ROOT, paths_file)
    (paths.artifacts / "faults").mkdir()
    disk.write_json(paths.artifacts / "faults/F04.json", read_json(output))
    task_ids = [r["task_id"] for r in document["rows"]]
    manifest = {"exp_id": "fault-report", "split": "dev", "preregistration": None,
        "task_ids": task_ids, "task_ids_sha256": "synthetic", "plan_sha256": "synthetic",
        "public": {q: {"event_id": "fabricated"} for q in task_ids}, "bootstrap_seed": 20261122,
        "plan": {"groups": ["G1"], "reps": 1, "references": {
            k: {"enabled": False} for k in ("rgold", "rref", "agentarts_g3")}}}
    disk.write_json(paths.artifacts / "exp_plan_fault-report.json", manifest)
    json_file, md_file = generate_report(ROOT, "fault-report", paths_config=paths_file)
    report = read_json(json_file)
    assert report["sections"][1]["data"]["G1"]["missing_scores"] == 5
    summary = report["sections"][10]["data"]["summary"][0]
    assert summary["scenario"] == "F04" and summary["group"] == "G3"
    assert summary["rewrite_rate"]["value"] == 1 and summary["actual_rejection_rate"]["value"] == 0
    assert summary["self_repair_rate"]["value"] is None and summary["self_repair_rate"]["denominator"] == 5
    markdown = md_file.read_text(encoding="utf-8")
    assert "## 11. 故障注入集（合成，不计入基准分）" in markdown and "| F04 | G3 | prefilled | 5 |" in markdown


@pytest.mark.parametrize("failure", ["exception", "cancel", "persist"])
async def test_gateway_file_fault_restores_during_bridge_and_audit_failures(runtime, monkeypatch, failure):
    task = runtime.paths.public_tasks / "dev/fabricated_optical_0_task0.json"
    public = read_json(task)
    source = runtime.paths.data_public / "images" / public["input_handles"]["@in.post_image.image_path"]["rel_path"]
    before = snapshot(source)
    original_call, original_write = runtime.bridge.inner.call, disk.write_json
    async def fail_call(*args, **kwargs):
        assert not source.exists()
        if failure == "cancel":
            raise asyncio.CancelledError
        if failure == "exception":
            raise RuntimeError("synthetic bridge failure")
        return await original_call(*args, **kwargs)
    def fail_write(path, value):
        if failure == "persist" and path.name == "fault_messages.json":
            raise OSError("synthetic audit failure")
        return original_write(path, value)
    monkeypatch.setattr(runtime.bridge.inner, "call", fail_call)
    monkeypatch.setattr(disk, "write_json", fail_write)
    await runtime.bridge.start()
    try:
        try:
            await run_instance(runtime, public["task_id"], "F02", "G3", "boundary-failure")
        except (OSError, asyncio.CancelledError):
            assert failure in {"cancel", "persist"}
    finally:
        await runtime.bridge.stop()
    assert snapshot(source) == before
    assert not source.with_name(source.name + ".fault-backup").exists()
