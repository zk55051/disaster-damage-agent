"""Official conversion, recorded gateway adapters and full split accounting."""

import json
from pathlib import Path

import pytest

from ddagent.eval.steps import Step, dora_steps, is_dora, steps_from_dora_run, steps_from_gateway
from ddagent.eval.to_dora import chosen_submit, convert_run, convert_session, map_handles, trajectory


@pytest.mark.parametrize("tool", ["gateway.task_submit_answer", "gateway.meta_inspect_scene", "gateway.ledger_list_artifacts",
    "gateway.task_open", "task_submit_answer", "task.submit_answer", "meta.inspect_scene", "ledger_list_artifacts"])
def test_gateway_alias_and_record_names_excluded(tool):
    s = Step(0, tool, "SUCCEEDED", True, {}, {}, {}, {})
    assert not is_dora(s) and trajectory([s], {}, "raw") == []


def test_mapping_preserves_answer_and_nested_business_session_fields():
    answer = {"session": 7, "nested": {"session": 3, "file": "@s2.mask_path"}}
    assert map_handles(answer, {"@s2.mask_path": "/synthetic/m.tif"}) == {
        "session": 7, "nested": {"session": 3, "file": "/synthetic/m.tif"}}
    s = Step(0, "calc.div", "SUCCEEDED", True, {"session": "token", "a": {"session": 3}}, None, {}, {})
    assert trajectory([s], {}, "raw")[0]["args"] == {"a": {"session": 3}}


def test_failed_rejected_replay_cache_and_resolved_fallback():
    steps = [Step(i, "ras.area", status, executed, {"mask_path": "@in.pre", "classes": [2]}, resolved,
             {}, {}, {"area_m2": 3}, {"code": "E-02"})
             for i, (status, executed, resolved) in enumerate([
                 ("SUCCEEDED", True, {"mask_path": "/actual/pre.tif", "classes": [3]}),
                 ("REJECTED", False, None), ("FAILED", True, {"classes": [2]}),
                 ("REPLAYED", False, None), ("SUCCEEDED", True, None)])]
    raw = trajectory(steps, {"@in.pre": "images/pre.tif"}, "raw")
    resolved = trajectory(steps, {"@in.pre": "images/pre.tif"}, "resolved")
    assert len(raw) == len(resolved) == 4
    assert raw[0]["args"]["classes"] == [2] and resolved[0]["args"]["classes"] == [3]
    assert resolved[1]["args"] == raw[1]["args"]
    assert json.loads(raw[1]["obs"][0]["text"]) == {"code": "E-02"}
    assert resolved[-1]["args"] == raw[-1]["args"]


def test_dora_adapter_real_paths_text_observations_and_duplicate_ids(tmp_path):
    row = {"question_id": "synthetic_0_task0", "task_category_code": "T1", "trajectory": [
        {"call": "seg_building_damage(pre_image_path)", "args": {"pre_image_path": "/real/pre.tif"},
         "obs": [{"text": '{"mask_path":"/real/mask.tif"}'}]},
        {"call": "ras_area(mask_path)", "args": {"mask_path": "/real/mask.tif"},
         "obs": [{"text": '{"status":"stub","error":"fabricated"}'}]}]}
    file = tmp_path / "benchmark.jsonl"
    file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    steps = steps_from_dora_run(tmp_path, row["question_id"])
    assert steps[0].tool == "seg.building_damage" and steps[0].args_raw == steps[0].args_resolved
    assert steps[0].outputs == {"mask_path": "/real/mask.tif"}
    assert steps[1].status == "FAILED" and not steps[1].outputs
    file.write_text((json.dumps(row) + "\n") * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        steps_from_dora_run(tmp_path, row["question_id"])
    assert dora_steps({"trajectory": []}) == []


@pytest.mark.parametrize("obs", [{}, {"count": 0, "note": "No input vector available; zero components."},
    {"note": "No input data available; returning empty result."}, {"error": ""}])
def test_rref_missing_observation_and_empty_envelopes_are_not_success(obs):
    s = dora_steps({"trajectory": [{"call": "ras.vectorize", "args": {}, "obs": obs}]})[0]
    assert s.status == "FAILED" and s.outputs == {}


@pytest.mark.anyio
async def test_real_gateway_conversion_selects_submit_and_file_answer(gateway_case, monkeypatch):
    from ddagent.eval.steps import read_gateway
    from ddagent.gateway.sessions import NewSession
    from ddagent.schemas.public_task import PublicTask

    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    c = gateway_case
    await c.bridge.start()
    state, _ = await c.store.create(NewSession(run_id="convert", task_id="synthetic_0_task0", group="G1", client="local_runner", split="dev"))
    await c.executor.handle_call("meta_inspect_scene", {"session": state.session})
    await c.executor.handle_call("seg_building_damage", {"session": state.session,
        "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
    await c.executor.handle_call("ras_area", {"session": state.session, "mask_path": "@s1.mask_path", "classes": [4], "pixel_size_m": .3})
    await c.executor.handle_call("task_submit_answer", {"session": state.session, "answer": {"area": 7}, "evidence": {}})
    await c.bridge.stop()
    directory = c.store.directory(state)
    run = read_gateway(directory)
    steps = steps_from_gateway(directory)
    assert sum(not is_dora(s) for s in steps) == 2
    public = PublicTask.model_validate_json((c.paths.public_tasks / "dev/synthetic_0_task0.json").read_text(encoding="utf-8"))
    record = convert_session(public, run, "raw")
    assert len(record["trajectory"]) == 2 and record["predicted_answer"] == {"area": 7}
    assert record["trajectory"][0]["args"]["pre_image_path"] == public.input_handles["@in.pre_image.image_path"].rel_path
    selected = run.submits[-1]
    run.submits.append(selected.model_copy(deep=True, update={"seq": selected.seq + 1, "verdict": "rejected", "answer": {"area": 999}}))
    assert chosen_submit(run).answer == {"area": 7}
    run.submits.append(selected.model_copy(deep=True, update={"seq": selected.seq + 2, "verdict": "accepted_unverified",
                                                           "answer": {"file": "@s1.mask_path"}}))
    assert convert_session(public, run, "resolved")["predicted_answer"] == {"file": run.registry.artifacts["@s1.mask_path"].path}
    fallback = selected.model_copy(deep=True, update={"verdict": "rejected", "submitted_by": "fallback"})
    run.submits = [fallback]
    assert chosen_submit(run) == fallback
    run.submits = []
    assert chosen_submit(run) is None
    for state_name in ("expired", "aborted", "infra_aborted"):
        run.session.state = state_name
        assert convert_session(public, run, "raw")["error"].startswith(state_name + ":")


def publish_dev(root):
    from ddagent.data.io import publish_files
    from ddagent.data.public_manifest import prepare_manifests
    from ddagent.prereg.snapshot import project_paths

    paths = project_paths(root)
    split = json.loads(paths.event_split.read_text(encoding="utf-8"))
    publish_files(prepare_manifests(paths.data_full, paths.public_tasks, "dev", split["dev_task_ids"],
        json.loads((root / "configs/event_map.overrides.json").read_text(encoding="utf-8"))))
    return paths, split["dev_task_ids"]


def test_missing_run_entire_split_atomic_and_duplicate_selection(synthetic_project):
    from ddagent.eval.steps import dora_records

    root = synthetic_project
    paths, ids = publish_dev(root)
    out = convert_run(root, "absent", "dev")
    for variant in ("raw", "resolved"):
        records = dora_records(out / f"dora_{variant}", ids)
        assert set(records) == set(ids)
        assert all(r["error"] == "missing_run" and r["predicted_answer"] is None and r["trajectory"] == [] for r in records.values())
    split = json.loads(paths.event_split.read_text(encoding="utf-8"))
    split["dev_task_ids"].append(ids[0])
    paths.event_split.write_text(json.dumps(split), encoding="utf-8")
    before = (out / "conversion.json").read_bytes()
    with pytest.raises(ValueError, match="unique"):
        convert_run(root, "absent", "dev")
    assert (out / "conversion.json").read_bytes() == before


@pytest.mark.parametrize("delta", [-1, 1])
def test_official_rejects_changed_selection_before_evaluator(synthetic_project, monkeypatch, delta):
    import ddagent.eval.official as module

    root = synthetic_project
    paths, ids = publish_dev(root)
    split = json.loads(paths.event_split.read_text(encoding="utf-8"))
    initial = ids[:2] if delta > 0 else ids
    split["dev_task_ids"] = initial
    paths.event_split.write_text(json.dumps(split), encoding="utf-8")
    out = convert_run(root, "selection", "dev")
    before = (out / "conversion.json").read_bytes()
    split["dev_task_ids"] = ids if delta > 0 else ids[:2]
    paths.event_split.write_text(json.dumps(split), encoding="utf-8")

    def forbidden(*args, **kwargs):
        pytest.fail("changed selection must fail before evaluator/gold")

    monkeypatch.setattr(module, "run_official", forbidden)
    with pytest.raises(ValueError, match="selection changed"):
        module.official_run(root, "selection", "resolved")
    assert (out / "conversion.json").read_bytes() == before


def test_last_attempt_numeric_selection_and_scope_validation(synthetic_project):
    from ddagent.data.io import json_bytes
    from ddagent.eval.to_dora import load_run
    from ddagent.hashing import sha256_file_uncached

    root = synthetic_project
    paths, ids = publish_dev(root)
    template = json.loads((Path(__file__).parents[1] / "fixtures/contracts.json").read_text(encoding="utf-8"))
    state = template["Session"]
    state.update(run_id="attempts", task_id=ids[0], public_task_sha256=sha256_file_uncached(paths.public_tasks / "dev" / (ids[0] + ".json")))
    for attempt in ("a1", "a2", "a10"):
        directory = paths.runs_root / "attempts" / ids[0] / attempt
        directory.mkdir(parents=True)
        (directory / "session.json").write_bytes(json_bytes({**state, "attempt_id": attempt}))
        (directory / "inputs.json").write_text("[]", encoding="utf-8")
    context = load_run(root, "attempts", "dev")
    assert context.sessions[ids[0]].session.attempt_id == "a10"
    corrupt = paths.runs_root / "attempts" / ids[0] / "a10/session.json"
    corrupt.write_bytes(json_bytes({**state, "attempt_id": "a2"}))
    with pytest.raises(ValueError, match="identity"):
        load_run(root, "attempts", "dev")


def test_rref_convert_missing_question_and_unknown_id(synthetic_project, tmp_path):
    from ddagent.eval.steps import dora_records

    root = synthetic_project
    paths, ids = publish_dev(root)
    directory = tmp_path / "rref"
    directory.mkdir()
    public = json.loads((paths.public_tasks / "dev" / (ids[0] + ".json")).read_text(encoding="utf-8"))
    from ddagent.data.task_identity import native_task_id

    row = {"question_id": native_task_id(ids[0], public["sample_id"], public["task_category_code"]),
           "sample_id": public["sample_id"], "task_category_code": public["task_category_code"],
           "predicted_answer": "Error: synthetic timeout", "error": "question_timeout", "trajectory": []}
    (directory / "benchmark.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    out = convert_run(root, "ref", "dev", source="rref", rref_dir=directory)
    records = dora_records(out / "dora_raw", ids)
    assert records[ids[0]]["error"] == "question_timeout" and records[ids[1]]["error"] == "missing_run"
    row["question_id"] = "unknown_task0"
    (directory / "benchmark.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unknown"):
        convert_run(root, "ref", "dev", source="rref", rref_dir=directory)
