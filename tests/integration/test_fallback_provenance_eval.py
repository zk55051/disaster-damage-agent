"""Closed fallback origins remain bound through conversion and source hashes."""

import json

import pytest

from ddagent.data.io import json_bytes, read_json
from ddagent.eval.steps import read_gateway
from ddagent.eval.to_dora import RunContext, convert_run, input_fingerprint
from ddagent.gateway.fallback_provenance import derive_last_submit
from ddagent.gateway.sessions import NewSession
from ddagent.gateway.submission import submit
from ddagent.schemas.public_task import PublicTask


async def completed_case(case, monkeypatch, *, mirror=True):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "n06-eval-synthetic-signing-" * 3)
    state, _ = await case.store.create(NewSession(run_id="fallback-eval", task_id="synthetic_0_task0", group="G3"))
    result = await case.executor.handle_call("task_submit_answer", {
        "session": state.session, "answer": {"area": 13.25}, "evidence": {"area": "@s999.area_m2"}})
    assert result["result"]["verdict"] == "rejected"
    selection = derive_last_submit(state, case.store.calls[state.session], case.store.submits[state.session], "c-0000")
    async with case.store.locks[state.session]:
        receipt, _ = submit(case.store, state, selection.answer, selection.evidence,
                            submitted_by="fallback", fallback_provenance=selection.provenance)
    assert receipt.verdict == "accepted_unverified"
    directory = case.store.directory(state)
    if mirror:
        (directory / "runner").mkdir()
        (directory / "runner/fallback_selection.json").write_bytes(json_bytes(selection.provenance))
    await case.store.close(state.session, "done")
    case.paths.event_split.write_bytes(json_bytes({"dev_task_ids": [state.task_id], "dev_events": ["synthetic"],
                                                 "test_task_ids": [], "test_events": []}))
    return directory, selection.provenance


@pytest.mark.anyio
async def test_last_submit_origin_is_validated_and_exported(gateway_case, monkeypatch):
    case = gateway_case
    directory, provenance = await completed_case(case, monkeypatch)
    observed = read_gateway(directory)
    assert observed.fallback_provenance == provenance
    public = PublicTask.model_validate(read_json(case.paths.public_tasks / "dev/synthetic_0_task0.json"))
    context = RunContext(case.paths, "fallback-eval", "dev", {public.task_id: public},
                         {public.task_id: observed}, "gateway")
    fingerprint = input_fingerprint(context)
    files = fingerprint["inputs"]["source_files"]
    assert all(f"synthetic_0_task0/a1/{name}" in files for name in
               ("fallback.json", "evidence/bundle.json", "runner/fallback_selection.json"))
    target = convert_run(case.config.paths_config.parent, "fallback-eval", "dev", paths_config=case.config.paths_config)
    converted = read_json(target / "conversion.json")
    assert converted["fallback_provenance"] == {public.task_id: provenance}
    assert converted["input_fingerprint"]["inputs"]["source_files"] == files
    records = [json.loads(line) for line in next((target / "dora_raw").glob("*/benchmark.jsonl")).read_text(encoding="utf-8").splitlines()]
    assert records[0]["predicted_answer"] == {"area": 13.25}
    assert "fallback_provenance" not in records[0]  # Official record shape remains unchanged.


@pytest.mark.anyio
@pytest.mark.parametrize("target", ["source", "receipt", "bundle", "bundle_answer", "bundle_evidence", "bundle_verdict",
                                   "mirror", "missing_authority", "replay"])
async def test_tampered_fallback_provenance_is_not_scored(gateway_case, monkeypatch, target):
    directory, _ = await completed_case(gateway_case, monkeypatch)
    if target == "source":
        path = directory / "fallback.json"
        value = read_json(path)
        value["answer_sha256"] = "0" * 64
    elif target == "receipt":
        path = directory / "submits.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        rows[-1]["answer"]["area"] = 99
        path.write_bytes(b"".join(json_bytes(row) for row in rows))
        with pytest.raises(ValueError, match="fallback"):
            read_gateway(directory)
        return
    elif target in {"bundle", "bundle_answer", "bundle_evidence", "bundle_verdict", "mirror"}:
        path = directory / ("runner/fallback_selection.json" if target == "mirror" else "evidence/bundle.json")
        value = read_json(path)
        if target == "bundle_answer":
            value["answer"]["area"] = 99
        elif target == "bundle_evidence":
            value["evidence"]["area"] = "@s997.area_m2"
        elif target == "bundle_verdict":
            value["verdict"] = "accepted"
        else:
            metadata = value if target == "mirror" else value["fallback_provenance"]
            metadata["source_submit_seq"] = 100
    elif target == "missing_authority":
        (directory / "fallback.json").unlink()
        with pytest.raises(ValueError, match="fallback"):
            read_gateway(directory)
        return
    else:
        path = directory / "replay_record.json"
        value = read_json(path)
        value["final"]["answer"]["area"] = 99
    path.write_bytes(json_bytes(value))
    with pytest.raises(ValueError, match="fallback"):
        read_gateway(directory)


@pytest.mark.anyio
async def test_server_origin_does_not_require_runner_mirror(gateway_case, monkeypatch):
    directory, provenance = await completed_case(gateway_case, monkeypatch, mirror=False)
    assert read_gateway(directory).fallback_provenance == provenance


@pytest.mark.anyio
async def test_legacy_fallback_keeps_conversion_fingerprint_shape(gateway_case, monkeypatch):
    case = gateway_case
    monkeypatch.setenv("DDA_SIGNING_SECRET", "n06-eval-synthetic-signing-" * 3)
    state, _ = await case.store.create(NewSession(run_id="legacy-fallback", task_id="synthetic_0_task0", group="G1"))
    async with case.store.locks[state.session]:
        submit(case.store, state, {"area": 2}, None, submitted_by="fallback")
    await case.store.close(state.session, "done")
    run = read_gateway(case.store.directory(state))
    assert run.fallback_provenance is None
    public = PublicTask.model_validate(read_json(case.paths.public_tasks / "dev/synthetic_0_task0.json"))
    case.paths.event_split.write_bytes(json_bytes({"dev_task_ids": [state.task_id], "dev_events": ["synthetic"],
                                                 "test_task_ids": [], "test_events": []}))
    context = RunContext(case.paths, state.run_id, "dev", {public.task_id: public}, {public.task_id: run}, "gateway")
    assert not any("fallback.json" in name or "evidence/bundle.json" in name for name in
                   input_fingerprint(context)["inputs"]["source_files"])
