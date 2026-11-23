"""Report identities come from actual attempts, never a directory's group label."""

from pathlib import Path

import pytest

from ddagent.data.io import json_bytes, read_json
from ddagent.eval.report import collect_run
from ddagent.eval.strict import strict_run
from ddagent.eval.to_dora import convert_run
from ddagent.gateway.sessions import NewSession
from tests.integration.test_rgold import setup

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio
IDENTITIES = [("G0", "G0", "local_runner"), ("G1", "G1", "local_runner"),
              ("G2", "G2", "local_runner"), ("G3", "G3", "local_runner"),
              ("AA-G3", "G3", "agentarts_batch"), ("RGOLD", "RGOLD", "rgold")]


def prepare(c, planned):
    root = setup(c)
    source = c.paths.data_full / "tasks/t1_perception_and_assessment.json"
    sample = read_json(source)[0]
    source.write_bytes(json_bytes([sample, {**sample, "sample_id": "synthetic_1"}]))
    partition = read_json(c.paths.event_split)
    ids = ["synthetic_0_task0", "synthetic_1_task0"]
    partition["dev_task_ids"] = ids
    c.paths.event_split.write_bytes(json_bytes(partition))
    if planned == "RGOLD":
        c.store.paths = c.paths.model_copy(update={"runs_root": c.paths.eval_root / "rgold_runs"})
    manifest = {"task_ids": ids, "split": "dev", "preregistration": None,
                "project_root": str(ROOT), "paths_config": str(root / "paths.yaml")}
    return root, manifest, "identity-" + planned


def evaluate(root, run_id, planned):
    convert_run(ROOT, run_id, "dev", paths_config=root / "paths.yaml",
                source="rgold" if planned == "RGOLD" else "gateway")
    return strict_run(ROOT, run_id, paths_config=root / "paths.yaml")


@pytest.mark.parametrize("planned,group,client", IDENTITIES)
async def test_expected_group_client_and_missing_question_retained(gateway_case, planned, group, client):
    c = gateway_case
    root, manifest, run_id = prepare(c, planned)
    state, _ = await c.store.create(NewSession(run_id=run_id, task_id="synthetic_0_task0", group=group, client=client))
    await c.store.close(state.session, "infra_aborted")
    strict_file = evaluate(root, run_id, planned)
    before = strict_file.read_bytes()
    result = collect_run(c.paths, manifest, run_id, planned, [])
    observed, missing = (result["strict_rows"][q] for q in manifest["task_ids"])
    assert (observed["group"], observed["client"]) == (group, client)
    assert (missing["group"], missing["client"], missing["identity_source"]) == (group, client, "plan_missing_run")
    assert missing["state"] == "missing_run" and not missing["completed"]
    assert len(result["official"]["resolved"]) == len(manifest["task_ids"])
    assert strict_file.read_bytes() == before


@pytest.mark.parametrize("planned,group,client", [
    ("G1", "G2", "local_runner"), ("G0", "G0", "g0"), ("G2", "G2", "faults"),
    ("G3", "G3", "agentarts_demo"), ("AA-G3", "G3", "local_runner"),
    ("AA-G3", "G2", "agentarts_batch"), ("RGOLD", "RGOLD", "local_runner"),
])
async def test_wrong_actual_group_or_client_rejected_even_after_evaluation(gateway_case, planned, group, client):
    c = gateway_case
    root, manifest, run_id = prepare(c, planned)
    state, _ = await c.store.create(NewSession(run_id=run_id, task_id="synthetic_0_task0", group=group, client=client))
    await c.store.close(state.session, "infra_aborted")
    evaluate(root, run_id, planned)
    with pytest.raises(ValueError, match="session group/client"):
        collect_run(c.paths, manifest, run_id, planned, [])


@pytest.mark.parametrize("record,field,value", [
    ("replay", "group", "G2"), ("replay", "client", "faults"),
    ("strict", "group", "G2"), ("strict", "client", "faults"),
])
async def test_each_receipt_identity_independently_checked(gateway_case, record, field, value):
    c = gateway_case
    root, manifest, run_id = prepare(c, "G1")
    state, _ = await c.store.create(NewSession(run_id=run_id, task_id="synthetic_0_task0", group="G1"))
    await c.store.close(state.session, "infra_aborted")
    if record == "replay":
        file = c.store.directory(state) / "replay_record.json"
        replay = read_json(file)
        replay[field] = value
        file.write_bytes(json_bytes(replay))
        evaluate(root, run_id, "G1")  # Fresh provenance must not hide wrong replay identity.
    else:
        file = evaluate(root, run_id, "G1")
        strict = read_json(file)
        strict["questions"][0][field] = value
        file.write_bytes(json_bytes(strict))
    with pytest.raises(ValueError, match="replay group/client" if record == "replay" else "strict question group/client"):
        collect_run(c.paths, manifest, run_id, "G1", [])


async def test_wrong_a1_not_hidden_by_correct_a2_and_no_evaluation_gate(gateway_case):
    c = gateway_case
    root, manifest, run_id = prepare(c, "G1")
    first, _ = await c.store.create(NewSession(run_id=run_id, task_id="synthetic_0_task0", group="G2"))
    with pytest.raises(ValueError, match="session group/client"):
        collect_run(c.paths, manifest, run_id, "G1", [])
    await c.store.close(first.session, "infra_aborted")
    second, _ = await c.store.create(NewSession(run_id=run_id, task_id="synthetic_0_task0", group="G1"))
    await c.store.close(second.session, "aborted")
    evaluate(root, run_id, "G1")
    with pytest.raises(ValueError, match="session group/client"):
        collect_run(c.paths, manifest, run_id, "G1", [])


async def test_entirely_missing_unknown_rows_bound_only_in_collected_copy(gateway_case):
    c = gateway_case
    root, manifest, run_id = prepare(c, "G1")
    file = evaluate(root, run_id, "G1")
    assert {r["group"] for r in read_json(file)["questions"]} == {"unknown"}
    before = file.read_bytes()
    result = collect_run(c.paths, manifest, run_id, "G1", [])
    assert all(r["group"] == "G1" and r["client"] == "local_runner" and not r["completed"]
               for r in result["strict_rows"].values())
    assert file.read_bytes() == before
