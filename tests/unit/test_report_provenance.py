"""Real fixed CPU evaluator with new fabricated records and strict provenance."""

import json
import shutil
from pathlib import Path

import pytest
import yaml

from ddagent.config import load_exp_plan
from ddagent.data.io import json_bytes, read_json
from ddagent.eval.official import official_run
from ddagent.eval.report import collect_run, generate_report
from ddagent.eval.strict import strict_run
from ddagent.eval.to_dora import convert_run
from ddagent.experiments.plan import prepare
from ddagent.hashing import sha256_file_uncached
from tests.unit.test_to_dora import publish_dev

ROOT = Path(__file__).resolve().parents[2]


def prepared(root):
    paths, ids = publish_dev(root)
    shutil.copyfile(ROOT / "configs/tool_contracts.json", root / "configs/tool_contracts.json")
    plan = load_exp_plan(ROOT / "configs/exp_plan_1126.example.yaml").model_dump(mode="json")
    plan.update(exp_id="audit", split="dev", reps=1, task_list="configs/event_split.json#dev_task_ids", groups=["G1"])
    plan["references"] = {"rgold": {"enabled": False}, "rref": {"enabled": False, "reps": 1}, "agentarts_g3": {"enabled": False, "reps": 1}}
    file = root / "configs/plan.yaml"
    file.write_text(yaml.safe_dump(plan), encoding="utf-8")
    manifest = prepare(root, file)
    paths.artifacts.mkdir(parents=True, exist_ok=True)
    (paths.artifacts / "exp_plan_audit.json").write_bytes(json_bytes(manifest))
    return paths, ids, manifest


def evaluate(root, run_id):
    official_run(root, run_id, "raw")
    official_run(root, run_id, "resolved")
    strict_run(root, run_id)


def test_stable_raw_resolved_strict_report_and_changed_source_refused(synthetic_project):
    root = synthetic_project
    paths, ids, manifest = prepared(root)
    run_id = "audit-G1-rep1"
    directory = convert_run(root, run_id, "dev")
    evaluate(root, run_id)
    conversion = (directory / "conversion.json").read_bytes()
    convert_run(root, run_id, "dev")
    assert conversion == (directory / "conversion.json").read_bytes()
    result = collect_run(paths, manifest, run_id, "G1", [])
    assert len(result["official"]["raw"]) == len(ids)
    output, markdown = generate_report(root, "audit")
    assert len(read_json(output)["sections"]) == 12 and "### raw" in markdown.read_text(encoding="utf-8")
    template = read_json(ROOT / "tests/fixtures/contracts.json")["Session"]
    directory = paths.runs_root / run_id / ids[0] / "a1"
    directory.mkdir(parents=True)
    state = {**template, "run_id": run_id, "task_id": ids[0], "attempt_id": "a1", "group": "G1",
             "public_task_sha256": sha256_file_uncached(paths.public_tasks / "dev" / (ids[0] + ".json"))}
    (directory / "session.json").write_bytes(json_bytes(state))
    (directory / "inputs.json").write_bytes(b"[]\n")
    with pytest.raises(ValueError, match="source bytes"):
        collect_run(paths, manifest, run_id, "G1", [])
    convert_run(root, run_id, "dev")
    with pytest.raises(ValueError, match="official scores are stale"):
        collect_run(paths, manifest, run_id, "G1", [])
    official_run(root, run_id, "raw")
    official_run(root, run_id, "resolved")
    with pytest.raises(ValueError, match="strict evaluation provenance"):
        collect_run(paths, manifest, run_id, "G1", [])
    strict_run(root, run_id)
    collect_run(paths, manifest, run_id, "G1", [])


def test_rref_same_directory_bytes_change_refused(synthetic_project):
    from ddagent.data.task_identity import native_task_id

    root = synthetic_project
    paths, ids, manifest = prepared(root)
    ref = root / "fabricated_ref"
    ref.mkdir()
    file = ref / "benchmark.jsonl"
    public = json.loads((paths.public_tasks / "dev" / (ids[0] + ".json")).read_text(encoding="utf-8"))
    row = {"question_id": native_task_id(ids[0], public["sample_id"], public["task_category_code"]),
           "sample_id": public["sample_id"], "task_category_code": public["task_category_code"],
           "predicted_answer": None, "trajectory": [], "error": "fabricated"}
    file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    run_id = "audit-RREF"
    convert_run(root, run_id, "dev", source="rref", rref_dir=ref)
    evaluate(root, run_id)
    collect_run(paths, manifest, run_id, "RREF", [])
    file.write_text(json.dumps({**row, "error": "changed same path"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="source bytes"):
        collect_run(paths, manifest, run_id, "RREF", [])


def test_report_records_changed_audit_docs_and_frozen_identity(synthetic_project):
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.snapshot import project_paths
    from tests.unit.test_prereg import commit

    root = synthetic_project
    plan = load_exp_plan(ROOT / "configs/exp_plan_1126.example.yaml").model_dump(mode="json")
    plan.update(exp_id="audit", groups=["G1"])
    plan["references"] = {"rgold": {"enabled": False}, "rref": {"enabled": False, "reps": 1}, "agentarts_g3": {"enabled": False, "reps": 1}}
    file = root / "configs/exp_plan_1126.yaml"
    file.write_text(yaml.safe_dump(plan), encoding="utf-8")
    freeze(root, stage=1)
    commit(root)
    freeze(root, stage=2)
    audit = root / "docs/05_experiments.md"
    audit.write_text("Changed fabricated audit documentation\n", encoding="utf-8")
    manifest = prepare(root, file)
    paths = project_paths(root)
    paths.artifacts.mkdir(parents=True, exist_ok=True)
    (paths.artifacts / "exp_plan_audit.json").write_bytes(json_bytes(manifest))
    output, _ = generate_report(root, "audit")
    appendix = read_json(output)["sections"][11]["data"]
    changed = [row for row in appendix["audit_document_snapshots"] if row["changed"]]
    assert len(changed) == 1 and changed[0]["path"] == "docs/05_experiments.md"
    assert changed[0]["current_sha256"] == sha256_file_uncached(audit)
    assert changed[0]["frozen_sha256"] != changed[0]["current_sha256"]
    assert changed[0]["change_description"] == "manual review required" and changed[0]["manual_signature"] == ""
