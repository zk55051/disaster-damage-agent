"""New fabricated gateway/R-gold records through the full conversion/strict path."""

import json
from pathlib import Path

import pytest

from ddagent.eval.strict import strict_run
from ddagent.eval.to_dora import convert_run
from tests.integration.test_rgold import execute, setup

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


async def test_rgold_independent_tree_cache_strict_and_disabled_answer_checks(gateway_case, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    c = gateway_case
    root = setup(c)
    await execute(root, run="strict-cold")
    await execute(root, run="strict-cached")
    for run_id in ("strict-cold", "strict-cached"):
        convert_run(ROOT, run_id, "dev", paths_config=root / "paths.yaml")
        result = json.loads(strict_run(ROOT, run_id, paths_config=root / "paths.yaml").read_text(encoding="utf-8"))
        assert result["source"] == "rgold" and result["summary"]["completion_rate"]["value"] == 1
        row = result["questions"][0]
        assert row["answer_checks"] == "off"
        assert row["resolved"]["strict_par_acc"] == 1
        assert row["resolved"]["exact_class_acc"]["value"] == 1
        assert row["resolved"]["strict_gsd_acc"]["value"] == 1
        assert row["resolved"]["upstream_wiring_acc"]["value"] == 1
        assert row["evidence"]["evidence_validity"]["value"] == 1
        assert not list(c.paths.runs_root.iterdir())


async def test_missing_and_zero_calls_retained_in_group_and_shadow_once(gateway_case, monkeypatch):
    from ddagent.gateway.sessions import NewSession

    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    c = gateway_case
    root = setup(c)
    # One fabricated gold case suffices for this adapter regression; clone it
    # as independent samples and publish their original public fixture records.
    source = c.paths.data_full / "tasks/t1_perception_and_assessment.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    source.write_text(json.dumps([{**data[0], "sample_id": f"synthetic_{i}"} for i in range(3)]), encoding="utf-8")
    split = json.loads(c.paths.event_split.read_text(encoding="utf-8"))
    split["dev_task_ids"] = [f"synthetic_{i}_task0" for i in range(3)]
    c.paths.event_split.write_text(json.dumps(split), encoding="utf-8")
    state, _ = await c.store.create(NewSession(run_id="retained", task_id="synthetic_0_task0", group="G1", split="dev"))
    await c.executor.handle_call("task_submit_answer", {"session": state.session, "answer": {"area": 9, "ratio": 3, "missing": None},
        "evidence": {"missing": "reason:no data"}})
    await c.store.create(NewSession(run_id="retained", task_id="synthetic_1_task0", group="G1", split="dev"))
    convert_run(ROOT, "retained", "dev", paths_config=root / "paths.yaml")
    result = json.loads(strict_run(ROOT, "retained", paths_config=root / "paths.yaml").read_text(encoding="utf-8"))
    assert result["summary"]["completion_rate"]["value"] == result["groups"]["G1"]["completion_rate"]["value"] == 1 / 3
    assert len(result["questions"]) == 3 and result["summary"]["shadow_violations"]["A1"] == 2
    assert result["questions"][-1]["state"] == "missing_run"
    assert result["questions"][-1]["resolved"]["strict_par_acc"] == 0


async def test_rref_full_strict_keeps_failure_and_missing(gateway_case):
    from ddagent.eval.steps import dora_records

    c = gateway_case
    root = setup(c)
    directory = root / "ref"
    directory.mkdir()
    record = {"question_id": "synthetic_0_task0", "sample_id": "synthetic_0", "task_category_code": "T1",
              "predicted_answer": {"area": 10.},
              "error": "synthetic failure", "trajectory": []}
    (directory / "benchmark.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    out = convert_run(ROOT, "ref", "dev", source="rref", rref_dir=directory, paths_config=root / "paths.yaml")
    result = json.loads(strict_run(ROOT, "ref", paths_config=root / "paths.yaml").read_text(encoding="utf-8"))
    assert len(result["questions"]) == 1 and not result["questions"][0]["completed"]
    assert result["questions"][0]["evidence"]["unsupported_assertion_rate"]["value"] == 1
    assert dora_records(out / "dora_resolved")["synthetic_0_task0"]["error"] == "synthetic failure"
