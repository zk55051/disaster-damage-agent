"""Synthetic final-answer and pairing counterexamples for the locked N07 rules."""

import copy

import pytest

from ddagent.eval.fault_value import classify_fault_value_row, summarize_fault_value


def row(task="q", group="G1", scenario="F04", clean=False, score=0., **updates):
    result = {"scenario": scenario, "task_id": task, "group": group, "clean": clean,
              "official_score": score, "answer": {"area": 10.}, "answer_fields": {"area": "scalar_numeric"},
              "verdict": "accepted", "submitted_by": "agent", "detected": True,
              "rejected": group != "G1", "rewritten": False, "false_interception": False,
              "repeated_same_error": False, "history_tool_rejections": int(group != "G1"),
              "history_answer_rejections": 0}
    result.update(updates)
    return result


def complete_rows(n=10):
    return [row(f"q{i}", group, clean=clean, score=1. if clean or group != "G1" else 0.)
            for i in range(n) for clean in (False, True) for group in ("G1", "G2", "G3")]


def test_history_tool_rejections_do_not_hide_final_confident_wrong_and_input_is_unchanged():
    source = row(group="G3", history_tool_rejections=7, history_answer_rejections=2)
    before = copy.deepcopy(source)
    result = classify_fault_value_row(source)
    assert result["confident_wrong"] is True
    assert result["history_tool_rejections"] == 7 and result["history_answer_rejections"] == 2
    assert result["warned_wrong"] is False and source == before


@pytest.mark.parametrize("verdict,channel", [("accepted_unverified", "agent"),
                                             ("accepted", "fallback"), ("accepted_unverified", "fallback")])
def test_unverified_and_every_fallback_are_warnings(verdict, channel):
    wrong = classify_fault_value_row(row(verdict=verdict, submitted_by=channel))
    correct = classify_fault_value_row(row(score=1., verdict=verdict, submitted_by=channel))
    assert wrong["warned_wrong"] is True and wrong["confident_wrong"] is False
    assert correct["warned_correct"] is True and correct["self_repaired"] is True


def test_null_missing_and_no_final_answer_remain_distinct():
    explicit = classify_fault_value_row(row(answer={"area": None}))
    missing = classify_fault_value_row(row(answer={}))
    absent = classify_fault_value_row(row(answer=None, verdict=None, submitted_by=None))
    nested = classify_fault_value_row(row(answer={"area": {"a": None, "b": 2.}}))
    assert explicit["null_leaf_count"] == 1 and explicit["missing_declared_fields"] == []
    assert missing["confident_wrong"] is False
    assert explicit["confident_wrong"] is True
    assert explicit["has_final_numeric_answer"] is False
    assert missing["null_leaf_count"] == 0 and missing["missing_declared_fields"] == ["area"]
    assert absent["has_final_answer"] is False and absent["confident_wrong"] is False
    assert nested["null_leaf_count"] == 1 and nested["observed_leaf_count"] == 2


def test_three_gates_and_exact_discordance_counts():
    result = summarize_fault_value(complete_rows())
    paired = result["primary_pairing"]
    assert paired["n_pairs"] == paired["b_g1_only"] == 10 and paired["c_g3_only"] == 0
    assert paired["reduction"] == 1. and paired["mcnemar_exact_p"] == 2 / 1024
    assert result["value_demonstrated"] is True
    assert all(g["available"] and g["pass"] for g in result["gates"].values())
    strata = next(s for s in result["strata"] if s["group"] == "G3" and not s["clean"])
    assert strata["history_tool_rejection_rate"]["value"] == 1.


def test_third_joint_gate_warned_correct_at_ten_percent_and_above():
    rows = complete_rows()
    controls = [r for r in rows if r["group"] == "G3" and r["clean"]]
    controls[0]["verdict"] = "accepted_unverified"
    result = summarize_fault_value(rows)
    assert result["gates"]["normal_correct_warning_limit"]["pass"] is True
    controls[1]["submitted_by"] = "fallback"
    result = summarize_fault_value(rows)
    assert result["gates"]["normal_correct_warning_limit"]["rate"]["value"] == .2
    assert result["value_demonstrated"] is False


def test_normal_score_gate_is_independent_of_warning_gate():
    rows = complete_rows()
    for r in rows:
        if r["group"] == "G3" and r["clean"] and r["task_id"] == "q0":
            r["official_score"] = 0.
    result = summarize_fault_value(rows)
    assert result["gates"]["normal_score_preserved"]["pass"] is False
    assert result["gates"]["normal_correct_warning_limit"]["pass"] is True
    assert result["value_demonstrated"] is False


@pytest.mark.parametrize("score,passed", [(.5, True), (.49, False)])
def test_exact_five_percentage_point_boundary_is_not_lost_to_float_subtraction(score, passed):
    rows = complete_rows()
    for r in rows:
        if r["group"] == "G3" and r["clean"] and r["task_id"] == "q0":
            r["official_score"] = score
    result = summarize_fault_value(rows)
    assert result["gates"]["normal_score_preserved"]["pass"] is passed


def test_small_exact_test_fails_despite_large_observed_reduction():
    result = summarize_fault_value(complete_rows(5))
    assert result["primary_pairing"]["reduction"] == 1.
    assert result["primary_pairing"]["mcnemar_exact_p"] == .0625
    assert result["gates"]["confident_wrong_reduction"]["pass"] is False


def test_missing_score_keeps_denominator_unknown_and_prevents_pass():
    rows = complete_rows()
    rows[0]["official_score"] = None
    result = summarize_fault_value(rows)
    paired = result["primary_pairing"]
    assert paired["n_pairs"] == 10 and paired["known_pairs"] == 9
    assert paired["reduction"] is paired["mcnemar_exact_p"] is None
    assert result["gates"]["confident_wrong_reduction"]["available"] is False
    assert result["value_demonstrated"] is False


def test_false_predicate_determines_false_event_without_imputing_unknown_score():
    absent = classify_fault_value_row(row(score=None, answer=None, verdict=None, submitted_by=None))
    empty = classify_fault_value_row(row(score=None, answer={}))
    accepted = classify_fault_value_row(row(score=None))
    warned = classify_fault_value_row(row(score=None, verdict="accepted_unverified"))
    assert absent["confident_wrong"] is empty["confident_wrong"] is False
    assert absent["warned_wrong"] is absent["warned_correct"] is False
    assert accepted["confident_wrong"] is None
    assert accepted["warned_wrong"] is accepted["warned_correct"] is False
    assert warned["confident_wrong"] is False
    assert warned["warned_wrong"] is warned["warned_correct"] is None
    assert all(r["official_score"] is r["self_repaired"] is None for r in (absent, empty, accepted, warned))


def test_known_false_event_with_unknown_score_does_not_open_primary_gate():
    rows = complete_rows()
    source = next(r for r in rows if r["task_id"] == "q0" and r["group"] == "G1" and not r["clean"])
    source.update(answer={}, official_score=None)
    result = summarize_fault_value(rows)
    pair = result["primary_pairing"]
    assert pair["complete"] is True and pair["score_complete"] is False and pair["scored_pairs"] == 9
    assert pair["reduction"] == .9
    assert result["gates"]["confident_wrong_reduction"]["available"] is False
    assert result["value_demonstrated"] is False
    stratum = next(r for r in result["strata"] if r["group"] == "G1" and not r["clean"])
    assert stratum["score_coverage"] == {"known": 9, "denominator": 10}
    assert stratum["confident_wrong_rate"] == {"numerator": 9, "denominator": 10, "known": 10, "value": .9}


def test_missing_planned_result_is_unknown_not_verified_absence_of_answer():
    rows = complete_rows()
    plan = [{name: r[name] for name in ("scenario", "task_id", "group", "clean")} for r in rows]
    rows = [r for r in rows if not (r["task_id"] == "q0" and r["group"] == "G1" and not r["clean"])]
    result = summarize_fault_value(rows, planned_cells=plan)
    assert result["primary_pairing"]["known_pairs"] == 9
    stratum = next(r for r in result["strata"] if r["group"] == "G1" and not r["clean"])
    assert stratum["confident_wrong_rate"]["known"] == 9
    assert stratum["final_answer_rate"]["known"] == stratum["null_refusal_rate"]["known"] == 9
    assert stratum["missing_field_rate"]["known"] == 9


def test_missing_planned_result_and_unpaired_controls_never_pass():
    rows = complete_rows()
    plan = [{name: r[name] for name in ("scenario", "task_id", "group", "clean")} for r in rows]
    rows = [r for r in rows if not (r["task_id"] == "q0" and r["group"] == "G3" and r["clean"])]
    result = summarize_fault_value(rows, planned_cells=plan)
    assert result["n_planned_cells"] == 60 and result["missing_result_cells"] == 1
    assert result["gates"]["normal_score_preserved"]["available"] is False
    assert result["gates"]["normal_correct_warning_limit"]["available"] is False
    assert result["value_demonstrated"] is False


def test_fault_keys_require_matching_controls_even_without_explicit_plan():
    rows = [r for r in complete_rows() if not (r["task_id"] == "q0" and r["clean"])]
    result = summarize_fault_value(rows)
    assert result["gates"]["normal_score_preserved"]["available"] is False


def test_unknown_detection_and_history_are_not_treated_as_no_event():
    source = row(detected=None, history_tool_rejections=None)
    result = summarize_fault_value([source])["strata"][0]
    assert result["detected_rate"] == {"numerator": 0, "denominator": 1, "known": 0, "value": None}
    assert result["history_tool_rejections"] is None
    assert result["history_tool_rejection_rate"]["value"] is None


def test_empty_and_no_correct_control_denominators_do_not_pass():
    empty = summarize_fault_value([])
    assert empty["value_demonstrated"] is False
    assert all(not g["available"] and not g["pass"] for g in empty["gates"].values())
    rows = complete_rows()
    for r in rows:
        if r["clean"]:
            r["official_score"] = 0.
    result = summarize_fault_value(rows)
    gate = result["gates"]["normal_correct_warning_limit"]
    assert gate["rate"]["denominator"] == 0 and gate["available"] is False and gate["pass"] is False


def test_cross_scenario_reuse_reported_with_separate_task_sensitivity():
    rows = complete_rows(6)
    rows += [{**r, "scenario": "F06"} for r in rows]
    result = summarize_fault_value(rows)
    assert result["primary_pairing"]["n_pairs"] == 12
    inference = result["inference"]
    assert inference["cross_scenario_dependence"] is True and inference["independent_task_count"] == 6
    assert inference["task_any_event_sensitivity"]["n_pairs"] == 6
    assert inference["task_any_event_sensitivity"]["mcnemar_exact_p"] == .03125


def test_infrastructure_scenarios_are_reported_outside_primary_gates():
    rows = complete_rows() + [row("infra", group="G1", scenario="F01")]
    result = summarize_fault_value(rows)
    assert result["primary_pairing"]["n_pairs"] == 10 and result["value_demonstrated"] is True
    assert any(s["scenario"] == "F01" for s in result["strata"])


@pytest.mark.parametrize("score", [True, float("nan"), float("inf"), -1., 1.1, "0"])
def test_invalid_scores_rejected(score):
    with pytest.raises(ValueError, match="official_score"):
        classify_fault_value_row(row(score=score))


def test_duplicate_unplanned_and_inconsistent_final_rows_rejected():
    with pytest.raises(ValueError, match="duplicate N07"):
        summarize_fault_value([row(), row()])
    with pytest.raises(ValueError, match="unplanned"):
        summarize_fault_value([row()], planned_cells=[])
    with pytest.raises(ValueError, match="absent final"):
        classify_fault_value_row(row(answer=None))
    with pytest.raises(ValueError, match="final answer requires"):
        classify_fault_value_row(row(submitted_by=None))
