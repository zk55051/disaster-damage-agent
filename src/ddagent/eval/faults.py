"""Evaluation-side fault aggregation; the fault runner never reads scores/gold."""

from pathlib import Path

from ddagent.config import PathsConfig
from ddagent.data.io import read_json
from ddagent.eval.official import parse_official
from ddagent.faults.run_faults import audit_hashes
from ddagent.faults.scenarios import SCENARIOS, classify, public_plan, repeated_error
from ddagent.hashing import canonical_json, sha256_file_uncached
from ddagent.ledger import store as disk
from ddagent.prereg.snapshot import project_paths
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.session import Session


def verify_row(row: dict) -> tuple[PathsConfig, Path]:
    paths = project_paths(Path(row["project_root"]), row["paths_config"])
    directory = disk.child(paths.runs_root, row["run_id"], row["task_id"], row["attempt_id"])
    if Path(row["directory"]) != directory or audit_hashes(directory) != row["audit_sha256"]:
        raise ValueError("fault audit source bytes changed")
    session = Session.model_validate(read_json(directory / "session.json"))
    if ((session.run_id, session.task_id, session.attempt_id, session.session, session.group, session.client) !=
        (row["run_id"], row["task_id"], row["attempt_id"], row["session"], row["group"], "faults")):
        raise ValueError("fault session identity differs")
    binding_file = directory / "preregistration_binding.json"
    binding = read_json(binding_file) if binding_file.exists() else None
    if binding != row["preregistration"] or row["source"] != "gateway":
        raise ValueError("fault registration/source differs")
    public_file = disk.child(paths.public_tasks, "dev", row["task_id"] + ".json")
    if (sha256_file_uncached(public_file) != session.public_task_sha256
            or public_plan(read_json(public_file), row["scenario"]) != row["public_plan"]):
        raise ValueError("fault public plan differs from the session manifest")
    records = [ToolCallRecord.model_validate_json(line).model_dump(mode="json") for line in
               (directory / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    expected = SCENARIOS[row["scenario"]].expectation(row["group"])
    execution = read_json(directory / "fault_execution.json")
    if (execution["filesystem"].get("diagnostic") == "Q2 stale envelope" and row["scenario"] == "F03"):
        expected.update(check="Q2", codes=["E-16"], action="reject")
    if canonical_json(expected) != canonical_json(row["expected"]):
        raise ValueError("fault expectation differs from 05 matrix")
    if (execution["executions"] != row["executions"] or execution["skipped"] != row["skipped"]
            or execution["filesystem"] != row["filesystem"] or execution["clean"] != row["clean"]
            or execution["mode"] != row["mode"]):
        raise ValueError("fault execution trace differs")
    actual = next((r for r in records if r["call_id"] == row["actual"]["call_id"]), None)
    if actual != row["actual"] or classify(actual, row["expected"]) != {
        k: row[k] for k in classify(actual, row["expected"])}:
        raise ValueError("fault classification differs from actual ToolCallRecord")
    continuation = {e["call_id"] for e in execution["executions"] if e["phase"] == "continuation"}
    repeated = repeated_error(records, expected, continuation)
    if row["repeated_same_error"] != (repeated if row["mode"] == "prefilled" and not row["clean"] else None):
        raise ValueError("fault repeated-error count differs from actual calls")
    if row["clean"]:
        false_events = [e for r in records for e in r["guard_events"] + r["shadow_events"]
                        if e["action"] in {"reject", "rewrite"}]
        if row["false_interception"] != bool(false_events) or row["skipped"]:
            raise ValueError("clean sequence was intercepted or not executed as declared")
    return paths, directory


def official_score(row: dict, paths: PathsConfig, sources: list) -> tuple[float | None, str]:
    if row["mode"] != "prefilled":
        return None, "not applicable to scripted detection"
    directory = disk.child(paths.eval_root, row["run_id"])
    score_file = directory / "official_resolved.json"
    if not score_file.is_file():
        return None, "pending independent official evaluation"
    from ddagent.eval.to_dora import load_run, validate_conversion

    conversion_file = directory / "conversion.json"
    conversion = read_json(conversion_file)
    provenance_file = score_file.with_suffix(".provenance.json")
    provenance = read_json(provenance_file)
    for file in (score_file, conversion_file, provenance_file):
        sources.append({"path": str(file), "status": "present", "sha256": sha256_file_uncached(file)})
    if (conversion["run_id"] != row["run_id"] or conversion["split"] != "dev" or
        conversion["source"] != "gateway" or conversion.get("preregistration") != row["preregistration"] or
        conversion["attempts"].get(row["task_id"]) != row["attempt_id"] or
        provenance.get("conversion_sha256") != sha256_file_uncached(conversion_file) or
        provenance.get("official_sha256") != sha256_file_uncached(score_file)):
        raise ValueError("fault official score identity is stale or mismatched")
    context = load_run(Path(row["project_root"]), row["run_id"], "dev", paths_config=row["paths_config"],
                       source="gateway", preregistration=(row["preregistration"] or {}).get("path"))
    validate_conversion(context, conversion, directory)
    selected = context.sessions.get(row["task_id"])
    if (selected is None or selected.session.attempt_id != row["attempt_id"] or
        selected.session.group != row["group"] or selected.session.client != "faults"):
        raise ValueError("fault official score uses another group/client/attempt")
    scores = parse_official(score_file, conversion["task_ids"])
    score = scores[row["task_id"]].task_score
    return score, "independent official resolved score" if score is not None else "official score missing"


def collect_faults(directory: Path, sources: list) -> list[dict]:
    results = []
    for file in sorted(directory.glob("*.json")):
        doc = read_json(file)
        sources.append({"path": str(file), "status": "present", "sha256": sha256_file_uncached(file)})
        if doc.get("schema_version") != "1.0" or not isinstance(doc.get("batches"), list):
            raise ValueError("invalid fault artifact")
        for batch in doc["batches"]:
            if batch["synthetic"] is not True or batch["included_in_benchmark"] is not False:
                raise ValueError("fault results must be separately synthetic")
            for group in batch["groups"]:
                rows = [r for r in batch["rows"] if r["group"] == group]
                if len({r["task_id"] for r in rows}) != len(rows) or len(rows) != batch["n_distinct_questions"] or len(rows) < 5:
                    raise ValueError("fault batch must retain >=5 distinct questions per group")
            for row in batch["rows"]:
                if row["scenario"] != batch["scenario"] or row["mode"] != batch["mode"] or row["group"] not in batch["groups"]:
                    raise ValueError("fault batch identity differs")
                if row["clean"]:
                    raise ValueError("a normal control cannot occupy a fault denominator")
                paths, _ = verify_row(row)
                control = row["control"]
                if (control["task_id"] != row["task_id"] or control["group"] != row["group"] or not control["clean"]
                        or control["scenario"] != row["scenario"] or control["public_plan"] != row["public_plan"]):
                    raise ValueError("fault/control pairing differs")
                verify_row(control)
                if row["scenario"] == "F03":
                    companion = row.get("q2_companion")
                    if (not companion or companion["task_id"] != row["task_id"] or
                        companion["group"] != row["group"] or companion["scenario"] != "F03" or
                        companion["clean"] or companion["expected"]["check"] != "Q2"):
                        raise ValueError("F03 requires the paired independent Q2 companion")
                    verify_row(companion)
                    for diagnostic in (row, companion):
                        fs = diagnostic["filesystem"]
                        if (not fs["restored"] or not fs["seeded"]["exists"] or fs["old_artifact_committed"] or
                            fs["seeded"] != fs["after_call_before_restore"] or
                            not fs["same_name_as_expected_output"]):
                            raise ValueError("F03 old-file isolation/restoration evidence differs")
                score, status = official_score(row, paths, sources)
                # Scores supplied in a fault JSON are never trusted.
                row.update(official_score=score, self_repaired=score == 1. if score is not None else None,
                           self_repair_status=status)
        results.append({"path": str(file), "results": doc,
                        "scope": "synthetic development faults; separately reported"})
    return results


def summarize_faults(artifacts: list[dict]) -> list[dict]:
    def rate(num, den):
        return {"numerator": num, "denominator": den, "value": num / den if den else None}
    summaries = []
    for artifact in artifacts:
        for batch in artifact["results"]["batches"]:
            for group in batch["groups"]:
                rows = [r for r in batch["rows"] if r["group"] == group]
                n = len(rows)
                pref = batch["mode"] == "prefilled"
                scored = sum(r["official_score"] is not None for r in rows) if pref else 0
                repair = rate(sum(r["self_repaired"] is True for r in rows), n) if pref and scored == n else {
                    "numerator": None, "denominator": n if pref else 0, "value": None}
                summaries.append({"scenario": batch["scenario"], "group": group, "mode": batch["mode"],
                    "batch_id": batch["batch_id"], "continuation": batch["continuation"],
                    "n_distinct_questions": len({r["task_id"] for r in rows}), "n_instances": n,
                    "detection_recall": rate(sum(r["detected"] for r in rows), n),
                    "expected_behavior_recall": rate(sum(r["expected_behavior_observed"] for r in rows), n),
                    "actual_rejection_rate": rate(sum(r["rejected"] for r in rows), n),
                    "rewrite_rate": rate(sum(r["rewritten"] for r in rows), n),
                    "handling_rate": rate(sum(r["handled"] for r in rows), n),
                    "false_interception_rate": rate(sum(r["control"]["false_interception"] for r in rows), n),
                    "self_repair_rate": repair, "official_score_coverage": rate(scored, n if pref else 0),
                    "repeated_same_error_rate": rate(sum(r["repeated_same_error"] is True for r in rows), n if pref else 0),
                    "synthetic": True, "included_in_benchmark": False,
                    "denominator": "paired distinct dev questions within this batch; shadow is detection, not rejection; missing scores keep repair null"})
    return summaries
