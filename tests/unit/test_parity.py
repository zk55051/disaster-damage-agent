"""Independent arithmetic with opposite rep1/three-repeat effects and missing cells."""

from copy import deepcopy

import pytest

from ddagent.eval.parity import build_parity
from ddagent.hashing import canonical_json, sha256_text


def matrix():
    ids = ["a", "b", "missing"]
    manifest = {"exp_id": "fake", "split": "dev", "task_ids": ids,
        "task_ids_sha256": sha256_text(canonical_json(ids)), "plan_sha256": "synthetic",
        "preregistration": {"version_id": "v2", "sha256": "synthetic"}}
    def run(group, rep, scores, counts):
        return {"run_id": f"fake-{group}-rep{rep}", "group": group,
            "official": {"resolved": {q: {"task_score": score} for q, score in zip(ids, scores, strict=True)}},
            "parity_records": {q: {"attempt_id": "a2", "state": "closed", "fallback": group == "AA-G3",
                "timeout": False, "tool_calls": count} for q, count in zip(ids, counts, strict=True) if count is not None}}
    runs = {"AA-G3": [run("AA-G3", 1, [0, 1, None], [2, 3, None])],
        "G3": [run("G3", 1, [1, 0, None], [4, 1, None]),
               run("G3", 2, [0, 1, None], [2, 3, None]), run("G3", 3, [0, 1, None], [3, 2, None])]}
    runs["G3"][0]["parity_records"]["b"].update(state="expired", timeout=True)
    return manifest, runs


def test_rep1_pairing_and_three_repeat_mean_keep_missing_denominator():
    manifest, runs = matrix()
    result = build_parity(manifest, runs)
    assert result["status"] == "incomplete" and result["planned_questions"] == 3
    assert result["per_task"]["a"]["versus_rep1"] == -1
    assert result["per_task"]["b"]["versus_rep1"] == 1
    assert result["per_task"]["a"]["versus_three_rep_mean"] == pytest.approx(-1 / 3)
    assert result["per_task"]["b"]["versus_three_rep_mean"] == pytest.approx(1 / 3)
    assert result["per_task"]["missing"]["versus_rep1"] == 0
    assert result["missing_score_cells"] == 4 and result["missing_scores_imputed_zero"]
    assert result["fallback_rate"]["numerator"] == 2 and result["fallback_rate"]["denominator"] == 3
    assert result["fallback_rate"]["value"] == 2 / 3 and result["fallback_rate"]["missing_questions"] == 1
    assert result["rates"]["G3-rep1"]["timeout_rate"]["value"] == 1 / 3
    assert result["per_task"]["a"]["tool_call_difference"] == -2
    assert result["per_task"]["b"]["tool_call_difference"] == 2
    assert result["per_task"]["a"]["tool_call_difference_three_rep_mean"] == -1
    assert result["per_task"]["b"]["tool_call_difference_three_rep_mean"] == 1
    assert result["tool_call_difference"] is None  # unknown missing-question count, never silently zero


def test_empty_denominators_are_null_and_no_three_repeat_stat_for_one_rep():
    manifest, runs = matrix()
    manifest.update(task_ids=[], task_ids_sha256=sha256_text(canonical_json([])))
    for group_runs in runs.values():
        for run in group_runs:
            run["official"]["resolved"] = {}
            run["parity_records"] = {}
    runs["G3"] = runs["G3"][:1]
    result = build_parity(manifest, runs)
    assert result["fallback_rate"]["value"] is result["timeout_rate"]["value"] is None
    assert result["versus_rep1"] is result["versus_three_rep_mean"] is result["tool_call_difference"] is None


@pytest.mark.parametrize("kind", ["id", "group", "tasks", "duplicate", "hash", "reps"])
def test_matrix_identity_cannot_be_relabeled_or_subsetted(kind):
    manifest, runs = deepcopy(matrix())
    if kind == "id":
        runs["AA-G3"][0]["run_id"] = runs["G3"][0]["run_id"]
    elif kind == "group":
        runs["AA-G3"][0]["group"] = "G3"
    elif kind == "tasks":
        runs["AA-G3"][0]["official"]["resolved"].pop("missing")
    elif kind == "duplicate":
        manifest["task_ids"].append("a")
    elif kind == "hash":
        manifest["task_ids_sha256"] = "old"
    else:
        runs["G3"] = runs["G3"][:2]
    with pytest.raises(ValueError):
        build_parity(manifest, runs)
