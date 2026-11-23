"""New synthetic gateway attempts through real fixed CPU official/strict evaluation."""

from pathlib import Path

import pytest
import yaml

from ddagent.data.io import json_bytes, read_json
from ddagent.eval.official import official_run
from ddagent.eval.parity import generate_parity, record_from_gateway
from ddagent.eval.report import generate_report, render_markdown
from ddagent.eval.steps import read_gateway
from ddagent.eval.strict import strict_run
from ddagent.eval.to_dora import convert_run
from ddagent.experiments.plan import prepare
from ddagent.gateway.sessions import NewSession
from ddagent.gateway.submission import submit
from tests.integration.test_rgold import setup

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


def saved_plan(c):
    root = setup(c)
    file = c.paths.data_full / "tasks/t1_perception_and_assessment.json"
    sample = read_json(file)[0]
    sample["tasks"][0]["final_answer"] = {"area": 100.}
    sample["tasks"][0]["eval_spec"] = {"area": "scalar_continuous"}
    sample["tasks"][0]["task_category_code"] = "T1"
    target = file.with_name("t1_perception_and_assessment.json")
    file.replace(target)
    file = target
    file.write_bytes(json_bytes([{**sample, "sample_id": f"synthetic_{i}"} for i in range(3)]))
    ids = [f"synthetic_{i}_task0" for i in range(3)]
    for qid in ids:
        file = c.paths.public_tasks / "dev" / (qid + ".json")
        public = read_json(file)
        public["answer_fields"] = {"area": "scalar_continuous"}
        file.write_bytes(json_bytes(public))
    partition = read_json(c.paths.event_split)
    partition["dev_task_ids"] = ids
    c.paths.event_split.write_bytes(json_bytes(partition))
    plan = yaml.safe_load((ROOT / "configs/exp_plan_1126.example.yaml").read_text(encoding="utf-8"))
    plan.update(exp_id="parity", split="dev", reps=3, groups=["G3"],
                task_list=str(c.paths.event_split) + "#dev_task_ids")
    plan["references"] = {"rgold": {"enabled": False}, "rref": {"enabled": False, "reps": 1},
                          "agentarts_g3": {"enabled": True, "reps": 1}}
    plan_file = root / "plan.yaml"
    plan_file.write_text(yaml.safe_dump(plan), encoding="utf-8")
    manifest = prepare(ROOT, plan_file, paths_config=root / "paths.yaml")
    c.paths.artifacts.mkdir(exist_ok=True)
    (c.paths.artifacts / "exp_plan_parity.json").write_bytes(json_bytes(manifest))
    return root, ids


def evaluate(root, run_id):
    convert_run(ROOT, run_id, "dev", paths_config=root / "paths.yaml")
    for variant in ("raw", "resolved"):
        official_run(ROOT, run_id, variant, paths_config=root / "paths.yaml")
    strict_run(ROOT, run_id, paths_config=root / "paths.yaml")


async def populate(c, root):
    for group, rep in [("G3", 1), ("G3", 2), ("G3", 3), ("AA-G3", 1)]:
        run_id = f"parity-{group}-rep{rep}"
        for task in (0, 1):  # third planned question deliberately absent on both sides
            request = NewSession(run_id=run_id, task_id=f"synthetic_{task}_task0", group="G3",
                                 client="agentarts_batch" if group == "AA-G3" else "local_runner")
            state, _ = await c.store.create(request)
            if group == "AA-G3" and task == 0:
                # Preserve failed a1; pairing and tool counts use its final a2.
                await c.call(state, "calc_div", a=1, b=2)
                await c.store.close(state.session, "infra_aborted")
                state, _ = await c.store.create(request)
            if group == "G3" and rep == 1 and task == 1:
                await c.store.close(state.session, "deadline")
                continue
            if task == 0 and (group == "AA-G3" or rep == 2):
                submit(c.store, state, {"area": 0}, None, submitted_by="fallback")
            else:
                await c.call(state, "meta_inspect_scene")  # excluded from DORA count
                value, ref = await c.chain(state)
                # Duplicate accepted data call: observed twice, counted once.
                repeated = await c.call(state, "ras_area", mask_path="@s1.mask_path", pixel_size_m=.3, classes=[3])
                assert repeated["result"]["area_m2"] == value
                accepted = await c.call(state, "task_submit_answer", answer={"area": value}, evidence={"area": ref})
                assert accepted["result"]["verdict"] == "accepted"
            await c.store.close(state.session, "done")
        evaluate(root, run_id)


async def test_report_with_enabled_platform_and_no_run_or_evaluation_directories(answer_gateway):
    c = answer_gateway
    root, ids = saved_plan(c)
    assert not (c.paths.eval_root / "parity-AA-G3-rep1").exists()
    output, markdown = generate_report(ROOT, "parity", paths_config=root / "paths.yaml")
    parity = read_json(c.paths.eval_root / "parity-AA-G3-rep1/parity.json")
    assert parity == read_json(output)["sections"][8]["data"]
    assert parity["status"] == "incomplete" and parity["planned_questions"] == len(ids)
    assert parity["missing_score_cells"] == 12
    assert parity["fallback_rate"]["denominator"] == parity["timeout_rate"]["denominator"] == len(ids)
    assert parity["fallback_rate"]["missing_questions"] == len(ids)
    assert markdown.read_text(encoding="utf-8") == render_markdown(read_json(output))


async def test_actual_scores_final_attempt_rates_and_symmetric_call_filter(answer_gateway):
    c = answer_gateway
    root, ids = saved_plan(c)
    await populate(c, root)
    file = generate_parity(ROOT, "parity", paths_config=root / "paths.yaml")
    parity = read_json(file)
    first, second, missing = (parity["per_task"][qid] for qid in ids)
    assert first["aa_score"] == 0 and first["local_scores"] == [1, 0, 1]
    assert first["versus_rep1"] == -1 and first["versus_three_rep_mean"] == pytest.approx(-2 / 3)
    assert second["aa_score"] == 1 and second["local_scores"] == [0, 1, 1]
    assert second["versus_rep1"] == 1 and second["versus_three_rep_mean"] == pytest.approx(1 / 3)
    assert missing["aa_score"] == missing["versus_rep1"] == 0  # official evaluator retains missing as zero
    assert missing["aa"] is None
    assert parity["versus_three_rep_mean"] == pytest.approx(-1 / 9)
    assert first["aa"]["attempt_id"] == "a2" and first["aa"]["tool_calls"] == 0
    assert first["local"][0]["tool_calls"] == second["aa"]["tool_calls"] == 2
    assert first["tool_call_difference"] == -2 and second["tool_call_difference"] == 2
    assert parity["tool_call_difference"] is None and parity["tool_call_difference_three_rep_mean"] is None
    assert parity["fallback_rate"]["numerator"] == 1 and parity["fallback_rate"]["denominator"] == 3
    assert parity["rates"]["G3-rep1"]["timeout_rate"]["numerator"] == 1
    assert parity["status"] == "incomplete" and parity["fallback_rate"]["missing_questions"] == 1
    report = read_json(c.paths.artifacts / "benchmark_parity.json")
    assert parity == report["sections"][8]["data"]
    cost = report["sections"][7]["data"]["AA-G3"]
    assert cost["tool_calls"] is None and cost["measured_attempts"] == 3  # missing third question keeps cost unknown
    assert cost["all_attempts_included"] and len(report["runs"]["AA-G3"][0]["attempts"][ids[0]]) == 2
    assert all(source["status"] in {"present", "missing"} for rows in parity["sources"].values() for source in rows)


@pytest.mark.parametrize("tamper", ["input", "official", "conversion", "strict", "client", "registration", "attempt", "taskset"])
async def test_parity_reuses_full_t15_provenance_checks(answer_gateway, tamper):
    c = answer_gateway
    root, ids = saved_plan(c)
    # Small zero-call, closed synthetic run is sufficient to test bindings.
    state, _ = await c.store.create(NewSession(run_id="parity-AA-G3-rep1", task_id=ids[0], group="G3", client="agentarts_batch"))
    await c.store.close(state.session, "infra_aborted")
    directory = c.store.directory(state)
    evaluate(root, state.run_id)
    eval_dir = c.paths.eval_root / state.run_id
    if tamper == "input":
        file = directory / "inputs.json"
        file.write_bytes(file.read_bytes() + b"\n")
    elif tamper == "attempt":
        await c.store.create(NewSession(run_id=state.run_id, task_id=ids[0], group="G3", client="agentarts_batch"))
    else:
        name = {"official": "official_resolved.json", "conversion": "conversion.json", "strict": "strict.json",
                "client": "strict.json", "registration": "conversion.json", "taskset": "conversion.json"}[tamper]
        file = eval_dir / name
        data = read_json(file)
        if tamper in {"official", "conversion"}:
            data["tampered"] = True
        elif tamper == "strict":
            data["input_fingerprint"] = None
        elif tamper == "client":
            data["questions"][0]["client"] = "local_runner"
        elif tamper == "registration":
            data["preregistration"] = {"version_id": "old"}
        else:
            data["task_ids"].pop()
        file.write_bytes(json_bytes(data))
    with pytest.raises(ValueError):
        generate_parity(ROOT, "parity", paths_config=root / "paths.yaml")


@pytest.mark.parametrize("tamper", ["submitter", "answer", "evidence", "verdict", "resolved", "phantom", "missing", "session"])
async def test_replay_final_is_checked_against_actual_accepted_submit(answer_gateway, tamper):
    c = answer_gateway
    state = await c.create(run="parity-consistency")
    if tamper != "phantom":
        submit(c.store, state, {"area": 0}, None, submitted_by="fallback")
    await c.store.close(state.session, "done")
    directory = c.store.directory(state)
    replay_file = directory / "replay_record.json"
    replay = read_json(replay_file)
    if tamper == "phantom":
        replay["final"] = {"answer": {}, "evidence": None, "verdict": "accepted",
                           "submitted_by": "agent", "answer_resolved": {}}
    elif tamper == "missing":
        replay["final"] = None
    elif tamper == "session":
        file = directory / "session.json"
        session = read_json(file)
        session["submitted_by"] = "agent"
        file.write_bytes(json_bytes(session))
    else:
        key, value = {"submitter": ("submitted_by", "agent"), "answer": ("answer", {"area": 1}),
            "evidence": ("evidence", {}), "verdict": ("verdict", "accepted"),
            "resolved": ("answer_resolved", {"area": 1})}[tamper]
        replay["final"][key] = value
    replay_file.write_bytes(json_bytes(replay))
    with pytest.raises(ValueError, match="durable accepted submission"):
        record_from_gateway(read_gateway(directory))


async def test_fresh_conversion_and_scores_cannot_hide_forged_final_submitter(answer_gateway):
    c = answer_gateway
    root, ids = saved_plan(c)
    state, _ = await c.store.create(NewSession(run_id="parity-AA-G3-rep1", task_id=ids[0],
                                             group="G3", client="agentarts_batch"))
    submit(c.store, state, {"area": 0}, None, submitted_by="fallback")
    await c.store.close(state.session, "done")
    file = c.store.directory(state) / "replay_record.json"
    replay = read_json(file)
    replay["final"]["submitted_by"] = "agent"
    file.write_bytes(json_bytes(replay))
    evaluate(root, state.run_id)  # All input/conversion/output hashes freshly valid.
    with pytest.raises(ValueError, match="replay final differs"):
        generate_parity(ROOT, "parity", paths_config=root / "paths.yaml")


async def test_infra_aborted_invalidates_prior_accepted_submit_without_inventing_fallback(answer_gateway):
    c = answer_gateway
    state = await c.create(run="parity-invalidated")
    submit(c.store, state, {"area": 0}, None, submitted_by="fallback")
    await c.store.close(state.session, "infra_aborted")
    run = read_gateway(c.store.directory(state))
    assert run.submits[-1].submitted_by == run.session.submitted_by == "fallback" and run.replay["final"] is None
    record = record_from_gateway(run)
    assert not record["fallback"] and not record["timeout"] and record["tool_calls"] == 0
    run.replay["final"] = {"answer": run.submits[-1].answer, "evidence": None, "verdict": "accepted_unverified",
                           "submitted_by": "fallback", "answer_resolved": run.submits[-1].answer}
    with pytest.raises(ValueError, match="replay final differs"):
        record_from_gateway(run)
