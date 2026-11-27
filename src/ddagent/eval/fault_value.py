"""Pure N07 summaries of independently verified, normalized development rows.

This module neither loads evidence nor establishes score provenance. Callers must
verify those sources first and retain every planned cell, including failed runs.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from ddagent.eval.stats import mcnemar_exact

MAIN_SCENARIOS = tuple(f"F{i:02d}" for i in range(4, 11))
CELL_FIELDS = ("scenario", "task_id", "group", "clean")
FLAGS = ("detected", "rejected", "rewritten", "false_interception", "repeated_same_error")


def _key(row: Mapping[str, Any]) -> tuple[str, str, str, bool]:
    scenario, task, group, clean = (row[name] for name in CELL_FIELDS)
    if (scenario not in {f"F{i:02d}" for i in range(1, 11)} or
            not isinstance(task, str) or not task or group not in {"G1", "G2", "G3"} or
            type(clean) is not bool):
        raise ValueError("invalid N07 planned cell identity")
    return scenario, task, group, clean


def _leaf_counts(value: Any) -> tuple[int, int]:
    if isinstance(value, dict):
        counts = [_leaf_counts(item) for item in value.values()]
        return sum(c[0] for c in counts), sum(c[1] for c in counts)
    return 1, int(value is None)


def _has_numeric(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_has_numeric(item) for item in value.values())
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def classify_fault_value_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Classify a verified final answer; historical rejection never hides it.

    Required inputs are cell identity, official_score, answer, answer_fields,
    verdict, and submitted_by. Optional detection flags use None for unknown.
    Missing answer fields and explicit null values are reported separately.
    """
    _key(row)
    score = row["official_score"]
    if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float)) or
                              not math.isfinite(score) or not 0 <= score <= 1):
        raise ValueError("official_score must be finite in [0, 1] or None")
    answer, fields = row["answer"], row["answer_fields"]
    if answer is not None and not isinstance(answer, dict):
        raise ValueError("answer must be a complete final object or None")
    if not isinstance(fields, dict) or any(not isinstance(k, str) for k in fields):
        raise ValueError("answer_fields must declare field names")
    verdict, submitted_by = row["verdict"], row["submitted_by"]
    if verdict not in {None, "accepted", "accepted_unverified", "rejected"}:
        raise ValueError("invalid final verdict")
    if submitted_by not in {None, "agent", "fallback"}:
        raise ValueError("invalid final submission channel")
    if answer is None and (verdict is not None or submitted_by is not None):
        raise ValueError("absent final answer cannot have a final verdict/channel")
    if answer is not None and (verdict is None or submitted_by is None):
        raise ValueError("a final answer requires its authoritative verdict/channel")
    flags = {}
    for name in FLAGS:
        value = row.get(name)
        if value is not None and type(value) is not bool:
            raise ValueError(f"{name} must be bool or None")
        flags[name] = value
    history = {}
    for name in ("history_tool_rejections", "history_answer_rejections"):
        value = row.get(name)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f"{name} must be a nonnegative integer or None")
        history[name] = value
    missing = sorted(name for name in fields if answer is None or name not in answer)
    leaves = [_leaf_counts(answer[name]) for name in fields if answer is not None and name in answer]
    leaf_count, null_count = sum(v[0] for v in leaves), sum(v[1] for v in leaves)
    has_submission = answer is not None
    has_final = bool(answer) and any(name in answer for name in fields)
    numeric_final = has_submission and any(_has_numeric(answer[name]) for name in fields if name in answer)
    warned = has_submission and (verdict == "accepted_unverified" or submitted_by == "fallback")
    confident = has_final and verdict == "accepted" and submitted_by == "agent"
    return {**{name: row[name] for name in CELL_FIELDS}, "official_score": score,
            "final_submission_present": has_submission, "has_final_answer": has_final, "has_final_numeric_answer": numeric_final, "warned": warned, "confident": confident,
            "confident_wrong": False if not confident else score < 1 if score is not None else None,
            "warned_wrong": False if not warned else score < 1 if score is not None else None,
            "warned_correct": False if not warned else score == 1 if score is not None else None,
            "self_repaired": score == 1 if score is not None else None,
            "missing_declared_fields": missing, "declared_field_count": len(fields),
            "observed_leaf_count": leaf_count, "null_leaf_count": null_count,
            "has_null": null_count > 0, **flags, **history}


def _rate(values: Sequence[bool | None]) -> dict[str, Any]:
    n = len(values)
    known = sum(v is not None for v in values)
    count = sum(v is True for v in values)
    return {"numerator": count, "denominator": n, "known": known,
            "value": count / n if n and known == n else None}


def _stratum(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n, scores = len(rows), [r["official_score"] for r in rows]
    scored = sum(v is not None for v in scores)
    result = {"scenario": rows[0]["scenario"], "group": rows[0]["group"], "clean": rows[0]["clean"],
              "n_instances": n, "missing_result_cells": sum(r.get("missing_result", False) for r in rows),
              "score_coverage": {"known": scored, "denominator": n},
              "official_mean": math.fsum(scores) / n if n and scored == n else None,
              "final_answer_rate": _rate([r["has_final_answer"] for r in rows]),
              "final_numeric_answer_rate": _rate([r["has_final_numeric_answer"] for r in rows]),
              "null_refusal_rate": _rate([r["has_null"] for r in rows]),
              "missing_field_rate": _rate([None if r.get("missing_result") else
                                           bool(r["missing_declared_fields"]) for r in rows]),
              "missing_declared_fields": sum(len(r["missing_declared_fields"]) for r in rows),
              "declared_fields": sum(r["declared_field_count"] for r in rows),
              "null_leaves": sum(r["null_leaf_count"] for r in rows),
              "observed_leaves": sum(r["observed_leaf_count"] for r in rows),
              "history_tool_rejections": (sum(r["history_tool_rejections"] for r in rows)
                  if all(r["history_tool_rejections"] is not None for r in rows) else None),
              "history_answer_rejections": (sum(r["history_answer_rejections"] for r in rows)
                  if all(r["history_answer_rejections"] is not None for r in rows) else None),
              "history_tool_rejection_rate": _rate([r["history_tool_rejections"] > 0
                  if r["history_tool_rejections"] is not None else None for r in rows]),
              "history_answer_rejection_rate": _rate([r["history_answer_rejections"] > 0
                  if r["history_answer_rejections"] is not None else None for r in rows])}
    for name in ("confident_wrong", "warned_wrong", "warned_correct", "self_repaired", *FLAGS):
        result[name + "_rate"] = _rate([r[name] for r in rows])
    return result


def _pair_summary(pairs: Sequence[tuple[bool | None, bool | None]]) -> dict[str, Any]:
    n = len(pairs)
    complete = bool(n) and all(a is not None and b is not None for a, b in pairs)
    known = [(a, b) for a, b in pairs if a is not None and b is not None]
    b = sum(a and not c for a, c in known)
    c = sum(not a and d for a, d in known)
    return {"n_pairs": n, "known_pairs": len(known), "complete": complete,
            "g1_confident_wrong": sum(a is True for a, _ in known),
            "g3_confident_wrong": sum(a is True for _, a in known),
            "g1_rate": sum(a for a, _ in known) / n if complete else None,
            "g3_rate": sum(a for _, a in known) / n if complete else None,
            "reduction": (b - c) / n if complete else None,
            "b_g1_only": b, "c_g3_only": c,
            "mcnemar_exact_p": mcnemar_exact(b, c) if complete else None}


def summarize_fault_value(rows: Sequence[Mapping[str, Any]], *,
                          planned_cells: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Apply the three user-approved N07 gates without loading any files.

    planned_cells contains the four cell identity fields. Missing planned runs
    keep their denominator and unknown score. Without it, rows define the plan.
    Nominal McNemar pairs are (scenario, task); task-level any-event sensitivity
    is descriptive and never replaces the locked primary decision.
    """
    by_key = {}
    for row in rows:
        key = _key(row)
        if key in by_key:
            raise ValueError("duplicate N07 result cell")
        by_key[key] = classify_fault_value_row(row)
    plan = [_key(row) for row in planned_cells] if planned_cells is not None else list(by_key)
    if len(set(plan)) != len(plan) or set(by_key) - set(plan):
        raise ValueError("duplicate planned cell or unplanned result")
    for key in plan:
        if key not in by_key:
            by_key[key] = classify_fault_value_row({**dict(zip(CELL_FIELDS, key, strict=True)),
                "official_score": None, "answer": None, "answer_fields": {},
                "verdict": None, "submitted_by": None})
            # An absent result is not evidence that its final answer was absent.
            # Keep unknown outcomes distinct from a verified aborted/no-answer run.
            by_key[key].update(missing_result=True, **dict.fromkeys((
                "final_submission_present", "has_final_answer", "has_final_numeric_answer", "warned",
                "confident", "confident_wrong", "warned_wrong", "warned_correct", "has_null")))
    ordered = [by_key[key] for key in sorted(plan)]
    strata = defaultdict(list)
    for row in ordered:
        strata[row["scenario"], row["group"], row["clean"]].append(row)
    main = [r for r in ordered if r["scenario"] in MAIN_SCENARIOS and r["group"] in {"G1", "G3"}]
    fault_ids = sorted({(r["scenario"], r["task_id"]) for r in main if not r["clean"]})
    fault_pairs = []
    task_pairs = defaultdict(list)
    for scenario, task in fault_ids:
        pair = tuple(by_key.get((scenario, task, group, False), {}).get("confident_wrong")
                     for group in ("G1", "G3"))
        fault_pairs.append(pair)
        task_pairs[task].append(pair)
    paired = _pair_summary(fault_pairs)
    scored_pairs = sum(all(by_key.get((scenario, task, group, False), {}).get("official_score") is not None
                           for group in ("G1", "G3")) for scenario, task in fault_ids)
    paired.update(score_complete=bool(fault_ids) and scored_pairs == len(fault_ids),
                  scored_pairs=scored_pairs)
    primary_available = paired["complete"] and paired["score_complete"]
    normal_ids = sorted(set(fault_ids) | {(r["scenario"], r["task_id"]) for r in main if r["clean"]})
    normal_scores = {g: [by_key.get((s, t, g, True), {}).get("official_score") for s, t in normal_ids]
                     for g in ("G1", "G3")}
    normal_complete = bool(normal_ids) and all(v is not None for scores in normal_scores.values() for v in scores)
    exact_means = {g: sum(Fraction(str(v)) for v in scores) / len(scores) if normal_complete else None
                   for g, scores in normal_scores.items()}
    means = {g: float(v) if v is not None else None for g, v in exact_means.items()}
    exact_difference = exact_means["G3"] - exact_means["G1"] if normal_complete else None
    difference = float(exact_difference) if normal_complete else None
    correct_g3 = [r for r in main if r["clean"] and r["group"] == "G3" and r["official_score"] == 1]
    warned_correct = _rate([r["warned"] for r in correct_g3])
    warning_available = normal_complete and bool(correct_g3)
    gates = {
        "confident_wrong_reduction": {"available": primary_available,
            "pass": primary_available and paired["reduction"] >= .30 and paired["mcnemar_exact_p"] < .05,
            "minimum_reduction": .30, "maximum_exclusive_p": .05},
        "normal_score_preserved": {"available": normal_complete,
            "pass": normal_complete and exact_difference >= Fraction(-5, 100), "minimum_difference": -.05,
            "g1_mean": means["G1"], "g3_mean": means["G3"], "difference": difference},
        "normal_correct_warning_limit": {"available": warning_available,
            "pass": warning_available and warned_correct["value"] <= .10,
            "maximum_rate": .10, "rate": warned_correct},
    }
    task_any_pairs = []
    for pairs in task_pairs.values():
        task_any_pairs.append(tuple(any(p[i] for p in pairs) if all(p[i] is not None for p in pairs)
                                    else None for i in (0, 1)))
    reused = sorted(task for task, pairs in task_pairs.items() if len(pairs) > 1)
    return {"schema_version": "1.0", "scope": "N07 development faults; separate from main benchmark",
            "n_planned_cells": len(plan), "n_result_cells": len(rows),
            "missing_result_cells": len(plan) - len(rows),
            "strata": [_stratum(strata[key]) for key in sorted(strata)],
            "primary_pairing": paired, "gates": gates,
            "value_demonstrated": all(g["pass"] for g in gates.values()),
            "inference": {"exploratory": True, "pair_unit": "(scenario, task_id)",
                "independent_task_count": len(task_pairs), "reused_tasks_across_scenarios": reused,
                "cross_scenario_dependence": bool(reused),
                "limitation": "Nominal instance-level exact p does not account for repeated tasks or event dependence; it is not confirmatory evidence.",
                "task_any_event_sensitivity": {"definition": "At least one confident wrong answer across selected fault scenarios per task; not the primary estimand.",
                                               **_pair_summary(task_any_pairs)}},
            "definitions": {"confident_wrong": "nonempty final object contains a declared field, score<1, final agent/accepted; historical rejection does not exclude it",
                "warning": "final accepted_unverified or fallback channel", "score_one": "official_score==1",
                "null_refusal_rate": "instances with explicit null in a declared answer field/leaf divided by all planned instances",
                "missing_field_rate": "instances lacking a declared top-level answer field; separate from null",
                "incomplete": "a false confidence/warning predicate determines a false event even without a score; missing result outcomes remain unknown; missing pair scores still prevent the primary gate, and zero denominator never passes"}}
