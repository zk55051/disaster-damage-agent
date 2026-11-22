"""JSON-only rendering, missing denominators and evidence-based decisions."""

from copy import deepcopy
from pathlib import Path

from ddagent.data.io import read_json
from ddagent.eval.report import TITLES, _costs, build_report, decisions, render_markdown
from ddagent.hashing import canonical_json, sha256_text


def strict(par, wiring, unsupported=.2, refusal=.1):
    return {"coverage_complete": True, "resolved": {"strict_par_acc": {"value": par},
        "upstream_wiring_acc": {"value": wiring}, "exact_class_acc": {"value": par}, "strict_gsd_acc": {"value": par}},
        "unsupported_assertion_rate": {"value": unsupported}, "answerable_refusal_rate": {"value": refusal},
        "evidence_validity": {"value": par}, "evidence_completion": {"value": par}}


def test_decisions_pass_fail_and_unknown_denominator_cost_manual_conditions():
    groups = {"G1": {"mean": .4, "completed_question_equivalents": 20},
              "G2": {"mean": .7, "completed_question_equivalents": 19},
              "G3": {"mean": .7}, "G0": {"mean": .8}}
    comparison = {"G2-G1": {"net_gain": 3, "gained_tasks": ["a", "b", "c"]}}
    metrics = {"G1": strict(.5, .5), "G2": strict(.8, .8), "G3": strict(.8, .8, .1), "G0": strict(.9, .9, .1)}
    guards = {"a": [{"call_id": "c-0000"}], "b": [{"call_id": "c-0001"}], "c": [{"call_id": "c-0002"}]}
    rows = decisions(groups, comparison, metrics, guards, n_tasks=20)
    assert [r["status"] for r in rows[:5]] == ["PASS"] * 5
    assert rows[5]["status"] == "PENDING_MANUAL"  # Cost unavailable, never assumed zero.
    assert all(r["status"] == "PENDING_MANUAL" and r["manual_signature"] == "" for r in rows[-2:])
    costs = {"G0": {"cost": 1, "currency": "CNY"}, "G2": {"cost": 2, "currency": "CNY"}}
    assert decisions(groups, comparison, metrics, guards, n_tasks=20, costs=costs)[5]["status"] == "PASS"
    bad = deepcopy(metrics)
    bad["G2"]["resolved"]["upstream_wiring_acc"]["value"] = None
    assert decisions(groups, comparison, bad, guards, n_tasks=20)[2]["status"] == "PENDING_MANUAL"
    guards["c"] = []
    assert decisions(groups, comparison, metrics, guards, n_tasks=20)[1]["status"] == "FAIL"
    groups["G2"]["completed_question_equivalents"] = 18
    assert decisions(groups, comparison, metrics, guards, n_tasks=20)[3]["status"] == "FAIL"


def missing_run(group, rep):
    return {"run_id": f"fake-{group}-rep{rep}", "group": group,
        "official": {v: {q: {"task_score": None} for q in ("a", "b")} for v in ("raw", "resolved")},
        "strict_rows": {}, "attempts": {"a": [], "b": []}, "guard_records": {"a": None, "b": None}}


def test_twelve_section_report_keeps_missing_questions_and_renders_only_saved_numbers():
    manifest = {"exp_id": "fake", "split": "test", "plan": {"groups": ["G1", "G2"]},
        "task_ids": ["a", "b"], "public": {"a": {"event_id": "event1"}, "b": {"event_id": "event2"}},
        "preregistration": None, "task_ids_sha256": "fabricated-list-sha", "plan_sha256": "fabricated-plan-sha", "bootstrap_seed": 20261127}
    runs = {g: [missing_run(g, r) for r in (1, 2, 3)] for g in ("G1", "G2")}
    report = build_report(manifest, runs)
    assert [s["title"] for s in report["sections"]] == list(TITLES)
    assert [s["title"] for s in report["sections"]] == read_json(Path(__file__).parents[1] / "snapshots/report_sections.json")
    main = report["sections"][1]["data"]["G1"]
    assert main["mean"] == main["completion_rate"] == 0 and main["missing_scores"] == 6
    metrics = report["sections"][2]["data"]["G1"]
    assert metrics["resolved"]["upstream_wiring_acc"]["value"] is None
    assert metrics["completion_rate"]["denominator"] == 6
    assert report["sections"][7]["data"]["G1"]["cost"] is None
    assert report["sections"][11]["data"]["environment_comparison"] == "unavailable"
    text = render_markdown(report)
    for number, title in enumerate(TITLES, 1):
        assert f"## {number}. {title}" in text
    report["sections"][1]["data"]["G1"]["mean"] = 0.1234567
    assert "0.1234567" in render_markdown(report)


def test_costs_include_all_attempts_disjoint_tool_times_and_unknowns():
    def replay(cost, wall):
        return {"llm": {"prompt_tokens": 1, "completion_tokens": 2, "cost_estimate": cost, "currency": "CNY"},
            "timing": {"wall_s": wall}, "counts": {"calls": 3, "cache_hits": 1}}
    run = {"attempts": {"a": [{"replay": replay(1, 2)}, {"replay": replay(2, 3)}]},
        "call_metrics_complete": True, "call_metrics": [
            {"cold_start": True, "cache_hit": False, "runtime_s": 1.25},
            {"cold_start": False, "cache_hit": False, "runtime_s": .5},
            {"cold_start": False, "cache_hit": True, "runtime_s": .1}]}
    costs = _costs([run], ["a"])
    assert costs["cost"] == 3 and costs["wall_s"] == 5
    assert costs["cold_start_tool_s"] == 1.25 and costs["hot_tool_s"] == .5 and costs["cache_hit_tool_s"] == .1
    assert costs["cold_start_wall_s"] is None
    run["attempts"]["a"][0]["replay"]["llm"]["cost_estimate"] = None
    assert _costs([run], ["a"])["cost"] is None


def test_single_rep_platform_report_does_not_invent_three_rep_mean():
    manifest = {"exp_id": "fake", "split": "dev", "plan": {"groups": ["G3"]},
        "task_ids": ["a", "b"], "public": {"a": {"event_id": "one"}, "b": {"event_id": "two"}},
        "preregistration": None, "task_ids_sha256": sha256_text(canonical_json(["a", "b"])),
        "plan_sha256": "fabricated", "bootstrap_seed": 20261127}
    runs = {"G3": [missing_run("G3", 1)], "AA-G3": [missing_run("AA-G3", 1)]}
    report = build_report(manifest, runs)
    platform = report["sections"][8]["data"]
    assert platform["status"] == "incomplete" and platform["local_reps"] == 1
    assert platform["versus_three_rep_mean"] is None
    assert all(row["versus_three_rep_mean"] is None for row in platform["per_task"].values())
