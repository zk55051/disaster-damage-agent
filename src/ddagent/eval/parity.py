"""AA once versus local G3 rep1, over the plan's entire question set (04 §8/9)."""

import math
from pathlib import Path

from ddagent.eval.stats import mean
from ddagent.eval.steps import GatewayRun, gateway_steps, is_dora
from ddagent.eval.strict import ratio
from ddagent.eval.to_dora import map_handles
from ddagent.hashing import canonical_json, sha256_text

CALL_BASIS = ("final attempt only; DORA calls including SUCCEEDED/FAILED/REJECTED and cache hits; "
              "exclude gateway tools, loop/reduce wrappers and REPLAYED; identical on both sides; "
              "infra attempts remain in report section 8 costs, not in final-attempt parity")
RATE_BASIS = ("numerator: planned questions with a durable final replay and the stated condition; "
              "denominator: all planned questions, including missing; incomplete values are lower bounds")


def record_from_gateway(run: GatewayRun) -> dict | None:
    """Check replay summaries against durable calls, accepted submit and Session."""
    replay, session = run.replay, run.session
    if not replay:
        return None
    if (session.state not in {"closed", "expired", "aborted", "infra_aborted"} or
            replay["state"] != session.state or replay["calls"] != [c.call_id for c in run.calls]):
        raise ValueError("parity replay differs from durable session/calls")
    accepted = next((s for s in reversed(run.submits) if s.verdict in {"accepted", "accepted_unverified"}), None)
    if session.submitted_by != (accepted.submitted_by if accepted else None):
        raise ValueError("parity session submitted_by differs from durable accepted submission")
    final = None
    if accepted and session.state != "infra_aborted":
        final = {"answer": accepted.answer, "evidence": accepted.evidence, "verdict": accepted.verdict,
                 "submitted_by": accepted.submitted_by,
                 "answer_resolved": map_handles(accepted.answer, {h: a.path for h, a in run.registry.artifacts.items()})}
    if replay.get("final") != final:
        raise ValueError("parity replay final differs from durable accepted submission")
    return {"attempt_id": session.attempt_id, "state": session.state,
            "fallback": bool(final and accepted.submitted_by == "fallback"), "timeout": session.state == "expired",
            "tool_calls": sum(is_dora(step) and step.status != "REPLAYED" for step in gateway_steps(run))}


def _score(run: dict, qid: str) -> float | None:
    value = run["official"]["resolved"][qid]["task_score"]
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or
                              not math.isfinite(value) or not 0 <= value <= 1):
        raise ValueError("invalid parity official score")
    return value


def _rates(run: dict, ids: list[str]) -> dict:
    records = run.get("parity_records", {})
    available = sum(q in records for q in ids)
    def rate(field):
        return {**ratio(sum(records[q][field] for q in ids if q in records), len(ids)),
                "observed_questions": available, "missing_questions": len(ids) - available,
                "complete": available == len(ids), "value_is_lower_bound": available != len(ids)}
    return {"fallback_rate": rate("fallback"), "timeout_rate": rate("timeout")}


def build_parity(manifest: dict, runs: dict[str, list[dict]]) -> dict:
    """Summarize collect_run outputs; file provenance is verified before collection.

    This pure function also supports incomplete synthetic summaries. For on-disk
    analysis use generate_parity/generate_report, never unvalidated hand-read JSON.
    """
    if not runs.get("AA-G3") or not runs.get("G3"):
        return {"status": "missing", "per_task": None}
    ids = manifest["task_ids"]
    if len(ids) != len(set(ids)) or manifest["task_ids_sha256"] != sha256_text(canonical_json(ids)):
        raise ValueError("parity question set/hash differs from plan")
    local = runs["G3"]
    if len(runs["AA-G3"]) != 1 or len(local) not in {1, 3}:
        raise ValueError("parity requires AA once and local G3 once or three times")
    aa = runs["AA-G3"][0]
    expected_runs = [(aa, f"{manifest['exp_id']}-AA-G3-rep1", "AA-G3"),
                     *[(run, f"{manifest['exp_id']}-G3-rep{rep}", "G3") for rep, run in enumerate(local, 1)]]
    for run, run_id, group in expected_runs:
        if run["run_id"] != run_id or run["group"] != group or set(run["official"]["resolved"]) != set(ids):
            raise ValueError("parity run/group/question set differs from plan")
    per_task = {}
    missing_scores = 0
    for qid in ids:
        aa_score, local_scores = _score(aa, qid), [_score(run, qid) for run in local]
        missing_scores += (aa_score is None) + sum(v is None for v in local_scores)
        aa_zero, local_zero = aa_score or 0., [v or 0. for v in local_scores]
        aa_record = aa.get("parity_records", {}).get(qid)
        local_records = [run.get("parity_records", {}).get(qid) for run in local]
        counts = [r["tool_calls"] if r else None for r in [aa_record, *local_records]]
        count_diff = counts[0] - counts[1] if all(v is not None for v in counts[:2]) else None
        mean_diff = counts[0] - mean(counts[1:]) if len(local) == 3 and all(v is not None for v in counts) else None
        per_task[qid] = {"aa_score": aa_score, "local_scores": local_scores,
            "missing_scores": aa_score is None or any(v is None for v in local_scores),
            "versus_rep1": aa_zero - local_zero[0],
            "versus_three_rep_mean": aa_zero - mean(local_zero) if len(local) == 3 else None,
            "aa": aa_record, "local": local_records,
            "tool_call_difference": count_diff, "tool_call_difference_three_rep_mean": mean_diff}
    def difference(field):
        values = [row[field] for row in per_task.values()]
        return mean(values) if values and all(v is not None for v in values) else None
    rates = {"AA-G3": _rates(aa, ids),
             **{f"G3-rep{rep}": _rates(run, ids) for rep, run in enumerate(local, 1)}}
    complete = not missing_scores and all(r["fallback_rate"]["complete"] for r in rates.values())
    return {"schema_version": "1.0", "status": "collected" if complete else "incomplete",
        "exp_id": manifest["exp_id"], "split": manifest["split"], "task_ids": ids,
        "task_ids_sha256": manifest["task_ids_sha256"], "preregistration": manifest["preregistration"],
        "plan_sha256": manifest["plan_sha256"], "local_reps": len(local),
        "planned_questions": len(ids), "missing_score_cells": missing_scores,
        "missing_scores_imputed_zero": bool(missing_scores),
        "score_basis": "official resolved task_score; missing scores imputed zero without dropping planned questions",
        "per_task": per_task, "versus_rep1": difference("versus_rep1"),
        "versus_three_rep_mean": difference("versus_three_rep_mean"),
        "fallback_rate": rates["AA-G3"]["fallback_rate"], "timeout_rate": rates["AA-G3"]["timeout_rate"],
        "rates": rates, "rate_basis": RATE_BASIS,
        "fallback_condition": "final accepted/accepted_unverified submission submitted_by=fallback",
        "timeout_condition": "gateway final session state=expired; API-only timeout is not inferred from missing submission",
        "api_timeout_rate": None,
        "tool_call_difference": difference("tool_call_difference"),
        "tool_call_difference_three_rep_mean": difference("tool_call_difference_three_rep_mean"),
        "tool_call_difference_unit": "mean per planned question; null when any paired final replay is missing",
        "tool_call_basis": CALL_BASIS,
        "sources": {run_id: run.get("sources", []) for run, run_id, group in expected_runs},
        "provenance_validation": "collect_run: input bytes, conversion/official SHA, strict binding, actual group/client, final attempt"}


def generate_parity(root: Path, exp_id: str, *, paths_config="configs/paths.yaml") -> Path:
    """Use the same validated collection/publication as report section 9."""
    from ddagent.data.io import read_json
    from ddagent.eval.report import generate_report
    from ddagent.ledger.store import child
    from ddagent.prereg.snapshot import project_paths

    output, _ = generate_report(root, exp_id, paths_config=paths_config)
    report = read_json(output)
    if report["sections"][8]["data"]["status"] == "missing":
        raise ValueError("parity requires enabled AA-G3 and local G3 in saved plan")
    return child(project_paths(root.resolve(), paths_config).eval_root, f"{exp_id}-AA-G3-rep1", "parity.json")
