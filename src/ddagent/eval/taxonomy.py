"""Ordered error attribution; R-gold is a reference, never an answer oracle."""

import json
import subprocess
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from ddagent.eval.official import parse_official
from ddagent.eval.runtime import child_environment, source_provenance


def classify_error(*, official_score: float | None, state: str, error: str | None, has_submission: bool,
                   unsupported_fields: int, field_scores: dict, rgold_field_scores: dict,
                   reference_match: dict, gold_tools: set[str], executed_tools: set[str],
                   parameter_mismatch: bool) -> str | None:
    if official_score is None or official_score >= 1:
        return None
    if state == "infra_aborted" or error:
        return "infra"
    if state == "expired" or not has_submission:
        return "timeout"
    if unsupported_fields:
        return "fake_success"
    if any(score < 1 and rgold_field_scores.get(field, 1) < 1 and reference_match.get(field) == 1
           for field, score in field_scores.items()):
        return "perception"
    if not gold_tools <= executed_tools:
        return "planning"
    if parameter_mismatch:
        return "parameter"
    return "other"


def _worker() -> None:
    """Call the installed pinned scorer with its unchanged field-specific rules."""
    from dora import evaluation as ev

    request = json.load(sys.stdin)
    result = {}
    for qid, case in request["cases"].items():
        _, fields = ev.score_task_answer(case["prediction"], case["reference"], case["eval_spec"],
            gsd_m=ev.get_gsd(case["sample"]), polygon_roots=tuple(Path(p) for p in request["polygon_roots"]))
        result[qid] = fields
    json.dump(result, sys.stdout)


def reference_matches(cases: dict, *, data_root: Path, polygon_roots: list[Path]) -> dict:
    source_provenance()
    completed = subprocess.run([sys.executable, "-B", "-c", "from ddagent.eval.taxonomy import _worker; _worker()"],
        input=json.dumps({"cases": cases, "polygon_roots": [str(p) for p in polygon_roots]}),
        env=child_environment(data_root), capture_output=True, text=True, encoding="utf-8", timeout=120)
    if completed.returncode:
        raise ValueError("official R-gold field comparison failed")
    result = json.loads(completed.stdout)
    if set(result) != set(cases):
        raise ValueError("incomplete official reference comparison")
    return result


def add_taxonomy(project_root: str | Path, run_id: str, rgold_run_id: str, *, variant="resolved",
                 paths_config="configs/paths.yaml") -> Path:
    from ddagent.data.gold import iter_gold_tasks
    from ddagent.data.io import json_bytes, publish_files, read_json
    from ddagent.eval.steps import dora_records, gateway_steps, is_dora
    from ddagent.eval.to_dora import load_run
    from ddagent.ledger.store import child
    from ddagent.pipelines.rgold import steps_of
    from ddagent.prereg.snapshot import project_paths

    root = Path(project_root).resolve()
    paths = project_paths(root, paths_config)
    output = child(paths.eval_root, run_id, "strict.json")
    report = read_json(output)
    context = load_run(root, run_id, report["split"], paths_config=paths_config, source=report["source"],
                       preregistration=(report.get("preregistration") or {}).get("path"))
    rgold = read_json(child(paths.eval_root, rgold_run_id, "conversion.json"))
    if rgold["source"] != "rgold" or rgold["split"] != report["split"] or set(rgold["task_ids"]) != set(context.public):
        raise ValueError("R-gold reference selection differs")
    scores = parse_official(child(paths.eval_root, run_id, f"official_{variant}.json"), context.public)
    reference_scores = parse_official(child(paths.eval_root, rgold_run_id, f"official_{variant}.json"), context.public)
    predictions = dora_records(child(paths.eval_root, run_id, f"dora_{variant}"))
    references = dora_records(child(paths.eval_root, rgold_run_id, f"dora_{variant}"))
    gold, requests = {}, {}
    for _, sample, index, task in iter_gold_tasks(paths.data_full):
        qid = f"{sample['sample_id']}_task{index}"
        if qid in context.public:
            gold[qid] = task
            requests[qid] = {"prediction": predictions[qid].get("predicted_answer") or {},
                "reference": references[qid].get("predicted_answer") or {}, "eval_spec": task["eval_spec"],
                "sample": {k: v for k, v in sample.items() if k != "tasks"}}
    matches = reference_matches(requests, data_root=paths.data_public,
        polygon_roots=[paths.data_full / "tasks", paths.eval_root / run_id, paths.eval_root / rgold_run_id])
    for row in report["questions"]:
        qid = row["task_id"]
        run = context.sessions[qid]
        if run:
            steps = gateway_steps(run)
        else:
            from ddagent.eval.steps import dora_steps

            steps = dora_steps(predictions[qid])
        parameter = row["resolved"]
        mismatch = any(m["denominator"] and m["numerator"] < m["denominator"] for m in
            (parameter[key] for key in ("exact_class_acc", "strict_gsd_acc", "upstream_wiring_acc")))
        category = classify_error(official_score=scores[qid].task_score, state=row["state"],
            error=predictions[qid].get("error"), has_submission=row["has_submission"],
            unsupported_fields=row["evidence"]["unsupported_assertion_rate"]["numerator"],
            field_scores=scores[qid].field_scores, rgold_field_scores=reference_scores[qid].field_scores,
            reference_match=matches[qid], gold_tools={s.tool for s in steps_of(gold[qid]["trajectory"])},
            executed_tools={s.tool for s in steps if is_dora(s) and s.executed_or_cached and s.status != "REPLAYED"},
            parameter_mismatch=mismatch)
        row["taxonomy"] = {"category": category, "official": asdict(scores[qid]),
            "rgold_official": asdict(reference_scores[qid]), "reference_field_match": matches[qid]}
    report["taxonomy_reference"] = {"run_id": rgold_run_id, "variant": variant,
                                    "notice": "R-gold is not a perfect answer oracle"}
    report["taxonomy_counts"] = dict(Counter(row["taxonomy"]["category"] for row in report["questions"]
                                             if row["taxonomy"]["category"] is not None))
    publish_files({output: json_bytes(report)})
    return output
