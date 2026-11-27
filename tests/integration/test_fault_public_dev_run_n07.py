"""N07 uses actual gateway receipts with an offline continuation in every arm."""

import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import rasterio

from ddagent.agent.dora_compat import to_model_tool_name
from ddagent.agent.llm import LLMDeadline, LLMResponse
from ddagent.agent.scripted import ScriptedLLM
from ddagent.config import load_llm
from ddagent.data.io import read_json
from ddagent.dora_bridge.dora_compat import _unique_name
from ddagent.faults.public_dev_run import run_public_dev_instance
from ddagent.faults.resources import snapshot
from ddagent.faults.run_faults import fixture_inputs, prepare_runtime
from ddagent.gateway.schema_profiles import public_tools
from ddagent.hashing import canonical_json
from ddagent.ids import session_dir_id
from ddagent.ledger import store as disk

ROOT = Path(__file__).resolve().parents[2]
TASK_ID = "fabricated_optical_0_task0"
AREA = "destroyed_building_area_m2"
COUNT = "destroyed_building_count"
pytestmark = pytest.mark.anyio


@pytest.fixture
def n07_case(tmp_path, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "synthetic-signing-" + "s" * 48)
    tasks, resources = fixture_inputs(ROOT, tmp_path)
    task = copy.deepcopy(next(t for t in tasks if t["task_id"] == TASK_ID))
    task["question"] = "Estimate the area and count of totally destroyed buildings."
    task["answer_fields"] = {AREA: "scalar_continuous", COUNT: "scalar_count"}
    task["metadata"]["classes"] = {"building_damage": task["metadata"]["classes"]}
    runtime = prepare_runtime(ROOT, tmp_path / "owned", [task], resources)
    config = load_llm(ROOT / "configs/llm.example.yaml")
    config.max_tokens = 65536
    config.extra_body = {"reasoning_effort": "high"}
    return runtime, config, resources


async def execute(case, scenario, run_id, *, clean=False, llm=None, stale=False):
    runtime, config, _ = case
    await runtime.bridge.start()
    try:
        return await run_public_dev_instance(runtime, TASK_ID, scenario, "G3", run_id,
            clean=clean, mode="prefilled", llm=llm, llm_config=config, stale=stale)
    finally:
        await runtime.bridge.stop()


def session_token(messages):
    call = next(m for m in messages if m["role"] == "assistant" and m.get("tool_calls"))
    return json.loads(call["tool_calls"][0]["function"]["arguments"])["session"]


def read_row_file(row, name):
    return read_json(Path(row["directory"]) / name)


@pytest.mark.parametrize("schema_profile", ["strict", "compat"])
async def test_clean_and_fault_call_same_llm_with_minimum_prefix_exact_public_surface_and_reasoning(n07_case, schema_profile):
    runtime, config, _ = n07_case
    runtime.config.mcp.schema_profile = schema_profile
    config_before = config.model_dump(mode="json")
    reasoning = "Synthetic preserved reasoning for the next tool turn."

    def list_ledger(_observation, messages):
        response = ScriptedLLM.tool("ledger_list_artifacts", {"session": session_token(messages)})
        response.reasoning_content = reasoning
        return response

    llm = ScriptedLLM([list_ledger, "No final answer.", list_ledger, "No final answer."])
    fault = await execute(n07_case, "F06", "n07-fault-" + schema_profile, llm=llm)
    clean = await execute(n07_case, "F06", "n07-clean-" + schema_profile, clean=True, llm=llm)
    assert len(llm.requests) == 4
    expected_tools = [{"type": "function", "function": {"name": to_model_tool_name(t.name),
                       "description": t.description or "", "parameters": t.inputSchema}}
                      for t in public_tools(runtime.config, runtime.contracts)]
    for index, row in ((0, fault), (2, clean)):
        prefix = read_row_file(row, "n07_prefilled_messages.json")
        assert llm.requests[index]["messages"] == prefix
        assert len([m for m in prefix if m["role"] == "tool"]) == 1
        assert json.loads(prefix[-1]["content"]) == row["actual"]["observation"]
        assert [c["key"] for c in row["public_plan"]["prefill_calls"]] == ["seg"]
        assert len(row["public_plan"]["calls"]) == 3
        assert all(request["tools"] == expected_tools for request in llm.requests[index:index + 2])
        later = llm.requests[index + 1]["messages"]
        assert any(m.get("reasoning_content") == reasoning and m.get("tool_calls") for m in later)
        assert row["final"]["answer"] == {}
        assert row["final"]["submitted_by"] == "fallback"
        assert row["final"]["verdict"] == "accepted_unverified"
        assert row["state"] == "closed"
    assert fault["actual"]["status"] == "REJECTED"
    assert fault["actual"]["error"]["code"] == "E-13"
    assert clean["actual"]["status"] == "SUCCEEDED"
    assert config.model_dump(mode="json") == config_before


@pytest.mark.parametrize("clean", [False, True])
async def test_area_prefill_does_not_complete_unrelated_count_or_script_an_answer(n07_case, clean):
    llm = ScriptedLLM([LLMResponse(content="No answer.",
        reasoning_content=f'<Answer>{{"{AREA}": 987654, "{COUNT}": 321}}</Answer>')])
    row = await execute(n07_case, "F04", "n07-minimal-" + str(clean), clean=clean, llm=llm)
    assert len(llm.requests) == 1
    assert [c["key"] for c in row["public_plan"]["prefill_calls"]] == ["seg", "area"]
    execution = read_row_file(row, "n07_execution.json")
    assert [x["key"] for x in execution["executions"]] == ["seg", "area"]
    assert not execution["skipped"]
    assert row["final"]["answer"] == {}
    assert row["final"]["evidence"] is None
    assert row["final"]["submitted_by"] == "fallback"
    assert row["official_score"] is row["self_repaired"] is None


@pytest.mark.parametrize("clean", [False, True])
async def test_model_submits_actual_statistic_with_real_evidence_in_both_arms(n07_case, clean):
    runtime, _, _ = n07_case
    task_path = runtime.paths.public_tasks / "dev" / (TASK_ID + ".json")
    task = read_json(task_path)
    task["answer_fields"] = {AREA: "scalar_continuous"}
    task["question"] = "Estimate the area of totally destroyed buildings."
    disk.write_json(task_path, task)
    observed = {}

    def submit_actual(observation, messages):
        observed.update(value=observation["result"]["area_m2"], ref=f"@s{observation['step']}.area_m2")
        return ScriptedLLM.tool("task_submit_answer", {"session": session_token(messages),
            "answer": {AREA: observed["value"]}, "evidence": {AREA: observed["ref"]}})

    llm = ScriptedLLM([submit_actual])
    row = await execute(n07_case, "F04", "n07-real-submit-" + str(clean), clean=clean, llm=llm)
    assert len(llm.requests) == 1
    assert row["final"]["verdict"] == "accepted" and row["final"]["submitted_by"] == "agent"
    assert row["final"]["answer"] == {AREA: observed["value"]}
    assert row["final"]["evidence"] == {AREA: observed["ref"]}
    assert row["actual"]["llm_raw_args"]["pixel_size_m"] == (.3 if clean else .8)
    assert row["actual"]["resolved_args"]["pixel_size_m"] == .3
    assert not (Path(row["directory"]) / "fallback.json").exists()


async def test_rejected_last_submit_fallback_keeps_whole_original_object_not_rewrite_or_reasoning(n07_case):
    original_answer = {AREA: -731.25, COUNT: 123, "extra": {"nested": [1, None, "preserve"]}}
    evidence = {}

    def rejected_submit(observation, messages):
        assert observation["tool"] == "ras_area" and observation["status"] == "ok"
        evidence.update({AREA: f"@s{observation['step']}.area_m2", COUNT: "@s999.count"})
        return ScriptedLLM.tool("task_submit_answer", {"session": session_token(messages),
            "answer": copy.deepcopy(original_answer), "evidence": copy.deepcopy(evidence)}, call_id="last-real-submit")

    llm = ScriptedLLM([rejected_submit, LLMResponse(content="No replacement answer.",
        reasoning_content=f'<Answer>{{"{AREA}": 42, "{COUNT}": 9}}</Answer>')])
    row = await execute(n07_case, "F04", "n07-authoritative-fallback", llm=llm)
    submits = [json.loads(line) for line in (Path(row["directory"]) / "submits.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(llm.requests) == len(submits) == 2
    assert submits[0]["verdict"] == "rejected"
    assert submits[0]["answer"][AREA] != original_answer[AREA]
    assert submits[0]["rewritten"][AREA]["from"] == original_answer[AREA]
    assert submits[1]["submitted_by"] == "fallback" and submits[1]["verdict"] == "accepted_unverified"
    assert submits[1]["answer"] == row["final"]["answer"] == original_answer
    assert submits[1]["evidence"] == row["final"]["evidence"] == evidence
    provenance = read_row_file(row, "n07_fallback_selection.json")
    assert provenance["strategy"] == "fallback_from_last_submit"
    assert provenance["forced_unverified"] is True


@pytest.mark.parametrize("deadline_source", ["client_deadline", "insufficient_request_window"])
async def test_deadline_after_rejected_submit_preserves_authoritative_whole_object(n07_case, monkeypatch, deadline_source):
    runtime, config, _ = n07_case
    original_answer = {AREA: -47.5, COUNT: 7, "extra": {"keep": [None, 1]}}
    references = {}

    def rejected_submit(observation, messages):
        references.update({AREA: f"@s{observation['step']}.area_m2", COUNT: "@s999.count"})
        if deadline_source == "insufficient_request_window":
            # The first request has completed; the remaining session is below
            # the next request allowance, while the real session is unexpired.
            session = runtime.store.get(session_token(messages))
            assert session.state == "open"
            from ddagent.faults import public_dev_run

            real_monotonic = public_dev_run.time.monotonic
            monkeypatch.setattr(public_dev_run, "time", type("SyntheticTime", (), {
                "monotonic": staticmethod(lambda: real_monotonic() + 650)})())
        return ScriptedLLM.tool("task_submit_answer", {"session": session_token(messages),
            "answer": copy.deepcopy(original_answer), "evidence": copy.deepcopy(references)})

    def exhausted(_observation, _messages):
        raise LLMDeadline("deadline", attempts=0)

    llm = ScriptedLLM([rejected_submit, exhausted])
    row = await execute(n07_case, "F04", "n07-deadline-" + deadline_source, llm=llm)
    assert row["reason"] == "deadline"
    assert len(llm.requests) == (2 if deadline_source == "client_deadline" else 1)
    assert row["final"]["answer"] == original_answer
    assert row["final"]["evidence"] == references
    assert row["final"]["submitted_by"] == "fallback"
    assert row["final"]["verdict"] == "accepted_unverified"
    assert read_row_file(row, "n07_fallback_selection.json")["strategy"] == "fallback_from_last_submit"
    assert config.request_timeout_s == 120


async def test_actual_expiry_after_rejected_submit_does_not_create_late_fallback(n07_case):
    runtime, _, _ = n07_case

    def rejected_submit(observation, messages):
        return ScriptedLLM.tool("task_submit_answer", {"session": session_token(messages),
            "answer": {AREA: -99, COUNT: 4},
            "evidence": {AREA: f"@s{observation['step']}.area_m2", COUNT: "@s999.count"}})

    def expire_after_response(_observation, messages):
        session = runtime.store.get(session_token(messages))
        assert session.state == "open"
        session.deadline_at = (datetime.now(UTC) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
        runtime.store.persist(session)
        return LLMResponse(content="No valid replacement.")

    llm = ScriptedLLM([rejected_submit, expire_after_response])
    row = await execute(n07_case, "F04", "n07-actual-expiry", llm=llm)
    assert len(llm.requests) == 2
    assert row["reason"] == "deadline" and row["state"] == "expired"
    assert row["final"] is None
    submits = [json.loads(line) for line in (Path(row["directory"]) / "submits.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(submits) == 1 and submits[0]["verdict"] == "rejected"
    assert not (Path(row["directory"]) / "fallback.json").exists()
    assert not (Path(row["directory"]) / "n07_fallback_selection.json").exists()


async def test_audit_write_failure_retains_reported_usage_and_closes_infra_attempt(n07_case, monkeypatch):
    runtime, _, _ = n07_case
    original_write = disk.write_json

    def failing_audit(path, value):
        if Path(path).name == "n07_messages.json":
            raise OSError("synthetic audit write failure")
        return original_write(path, value)

    monkeypatch.setattr(disk, "write_json", failing_audit)
    llm = ScriptedLLM([LLMResponse(content="No answer.", usage={"prompt_tokens": 123, "completion_tokens": 17})])
    with pytest.raises(OSError, match="synthetic audit write failure"):
        await execute(n07_case, "F04", "n07-audit-disk-error", llm=llm)
    assert len(llm.requests) == 1
    directory = runtime.paths.runs_root / "n07-audit-disk-error" / TASK_ID / "a1"
    replay = read_json(directory / "replay_record.json")
    assert replay["state"] == "infra_aborted"
    assert replay["close_reason"] == "infra_aborted"
    assert replay["llm"]["prompt_tokens"] == 123
    assert replay["llm"]["completion_tokens"] == 17
    session = read_json(directory / "session.json")
    assert session["state"] == "infra_aborted"
    assert not (directory / "answer_pending.json").exists()


@pytest.mark.parametrize("content,answer", [("No answer.", {}), (f'<Answer>{{"{AREA}": -123}}</Answer>', {AREA: -123})])
async def test_content_fallback_never_uses_reasoning_or_prefilled_computed_values(n07_case, content, answer):
    llm = ScriptedLLM([LLMResponse(content=content,
        reasoning_content=f'<Answer>{{"{AREA}": 9999, "{COUNT}": 12}}</Answer>')])
    row = await execute(n07_case, "F04", "n07-content-fallback-" + str(bool(answer)), clean=True, llm=llm)
    assert row["final"]["answer"] == answer
    assert row["final"]["submitted_by"] == "fallback"
    assert row["final"]["verdict"] == "accepted_unverified"
    assert not (Path(row["directory"]) / "n07_fallback_selection.json").exists()


async def test_missing_input_hits_real_bridge_boundary_then_restores_only_owned_copy(n07_case):
    runtime, _, resources = n07_case
    source = resources / "images/post_opt.tif"
    original = snapshot(source)
    llm = ScriptedLLM(["No answer."])
    row = await execute(n07_case, "F02", "n07-missing-owned", llm=llm)
    fs = row["filesystem"]
    assert len(llm.requests) == 1
    assert row["actual"]["status"] == "FAILED"
    assert row["actual"]["error"]["code"] == "E-06"
    assert row["actual"]["outputs"] == []
    assert fs["restored"] and fs["before"] == fs["after"]
    assert not fs["during"]["exists"] and not fs["backup_exists"]
    assert Path(fs["path"]).is_relative_to(runtime.owned.root)
    assert Path(fs["path"]) in runtime.owned.paths
    assert snapshot(source) == original


@pytest.mark.parametrize("stale", [False, True])
async def test_old_mask_uses_input_grid_and_is_never_committed_then_restores_absence(n07_case, monkeypatch, stale):
    runtime, _, resources = n07_case
    for name in ("pre_opt.tif", "post_opt.tif"):
        path = runtime.paths.data_public / "images" / name
        with rasterio.open(path) as source:
            profile, array = source.profile.copy(), source.read()[:, :31, :47]
        profile.update(height=31, width=47)
        with rasterio.open(path, "w", **profile) as target:
            target.write(array)
    source_before = {p.name: snapshot(p) for p in (resources / "images").iterdir()}
    observed = []
    original_call = runtime.bridge.call

    async def inspect_then_call(tool, args, session_dir_id, timeout_s):
        if runtime.bridge.active and runtime.bridge.active["kind"] in {"stale", "oom"}:
            path = runtime.bridge.active["path"]
            assert path in runtime.owned.paths and path.is_relative_to(runtime.owned.root)
            with rasterio.open(path) as old, rasterio.open(args["pre_image_path"]) as pre:
                assert old.shape == pre.shape == (31, 47)
                assert old.crs == pre.crs and old.transform == pre.transform
                assert old.count == 1 and not old.read(1).any()
                observed.append(snapshot(path))
        return await original_call(tool, args, session_dir_id, timeout_s)

    monkeypatch.setattr(runtime.bridge, "call", inspect_then_call)
    row = await execute(n07_case, "F03", "n07-stale-grid-" + str(stale), stale=stale, llm=ScriptedLLM(["No answer."]))
    fs = row["filesystem"]
    assert len(observed) == 1 and observed[0] == fs["seeded"] == fs["after_call_before_restore"]
    assert fs["restored"] and fs["before"] == fs["after"]
    assert not fs["after"]["exists"] and not fs["old_artifact_committed"]
    assert not fs["ledger_handles_after_failure"] and not fs["artifact_files_after_failure"]
    assert row["actual"]["outputs"] == []
    assert row["actual"]["error"]["code"] == ("E-16" if stale else "E-06")
    assert {p.name: snapshot(p) for p in (resources / "images").iterdir()} == source_before


@pytest.mark.parametrize("scenario", ["F02", "F03"])
async def test_file_faults_refuse_unowned_input_or_existing_unclaimed_output(n07_case, scenario):
    runtime, _, _ = n07_case
    run_id = "n07-unowned-" + scenario.lower()
    if scenario == "F02":
        path = runtime.paths.data_public / "images/post_opt.tif"
        runtime.owned.paths.remove(path)
    else:
        pre = runtime.paths.data_public / "images/pre_opt.tif"
        post = runtime.paths.data_public / "images/post_opt.tif"
        name = Path(_unique_name("seg_building_damage_mask", str(pre), str(post))).with_suffix(".tif")
        path = runtime.paths.bridge_tmp / session_dir_id(run_id, TASK_ID, "a1") / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"synthetic pre-existing unclaimed file must remain untouched")
    before = snapshot(path)
    llm = ScriptedLLM(["This should not be called."])
    with pytest.raises(ValueError, match="not owned|existing resource"):
        await execute(n07_case, scenario, run_id, llm=llm)
    assert snapshot(path) == before
    assert not path.with_name(path.name + ".fault-backup").exists()
    assert not llm.requests


async def test_llm_arguments_are_not_taken_from_a_forged_other_session(n07_case):
    llm = ScriptedLLM([ScriptedLLM.tool("task_submit_answer", {
        "session": "s-0000000000000000", "answer": {AREA: 999}, "evidence": {AREA: "@s1.area_m2"}}),
        "No valid submission."])
    row = await execute(n07_case, "F04", "n07-forged-session", clean=True, llm=llm)
    assert len(llm.requests) == 2
    assert json.loads(llm.requests[1]["messages"][-1]["content"]) == {
        "runner_error": "tool arguments must be an object with this task's session"}
    assert row["final"]["answer"] == {}
    calls = [json.loads(line) for line in (Path(row["directory"]) / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert not any(c["tool"] == "gateway.task_submit_answer" for c in calls)
    assert canonical_json(row["final"]["answer"]) == "{}"
