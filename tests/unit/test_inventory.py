"""Inventory must never serialize questions or answers."""

import json

import pytest


def test_inventory_counts_headers_and_safe_output(mini_data, event_overrides, tmp_path):
    from ddagent.data.inventory import build_inventory, write_inventory

    rows, summary = build_inventory(mini_data, event_overrides)
    assert len(rows) == 7
    assert summary["qualifying_questions"] == 6
    assert summary["all_event_count"] == 4
    assert summary["event_count_matches_45"] is False
    assert summary["tool_frequencies"]["ras.area"] == 9
    assert rows[0]["pre_format"] == "GTiff" and rows[0]["pre_has_crs"] is True
    assert all(r["has_vector_layer"] for r in rows)
    assert sorted({r["post_modality"] for r in rows}) == ["optical", "sar"]
    assert all("tool.loop" not in r["tools"] for r in rows)
    write_inventory(tmp_path / "out", rows, summary)
    csv = (tmp_path / "out/inventory.csv").read_text(encoding="utf-8")
    assert "Compute this" not in csv and "final_answer" not in csv and "eval_spec" not in csv
    assert "area_m2" not in json.dumps(summary)


def test_greedy_whitelist_ties_and_unreachable_coverage():
    from ddagent.data.inventory import draft_whitelist

    rows = [{"qualifying": True, "tools": "seg.building_damage|ras.area|ras.area"}] * 20
    draft = draft_whitelist(rows)
    assert draft["tools"] == ["ras.area", "seg.building_damage"]
    assert draft["approved_by"] is None and draft["coverage"] == 1
    again = draft_whitelist(list(reversed(rows)))
    assert {k: v for k, v in again.items() if k != "generated_at"} == {
        k: v for k, v in draft.items() if k != "generated_at"}
    difficult = [{"qualifying": True, "tools": "|".join(f"fake.t{i}" for i in range(12))}]
    result = draft_whitelist(difficult)
    assert len(result["tools"]) == 11 and result["coverage_target_met"] is False
    assert result["coverage"] == 0
    tied = [{"qualifying": True, "tools": "z.x|a.x"}]
    assert draft_whitelist(tied)["tools"] == ["a.x", "z.x"]


def test_expanded_draft_limit_is_explicit_and_old_default_remains():
    from ddagent.data.inventory import draft_whitelist

    rows = [{"qualifying": True, "tools": "|".join(f"fake.t{i}" for i in range(12))}]
    assert not draft_whitelist(rows)["coverage_target_met"]
    expanded = draft_whitelist(rows, max_dora_tools=12)
    assert expanded["coverage"] == 1 and len(expanded["tools"]) == 12
    assert "dora_tool_limit=12" in expanded["source"]
    for invalid in (0, 63, True):
        with pytest.raises(ValueError, match="between"):
            draft_whitelist(rows, max_dora_tools=invalid)


def test_empty_inventory_and_unknown_tools_are_explicit():
    from ddagent.data.inventory import draft_whitelist

    with pytest.raises(ValueError, match="qualifying"):
        draft_whitelist([])
    with pytest.raises(ValueError, match="unknown"):
        draft_whitelist([{"qualifying": True, "tools": "fake.unknown"}], known_tools={"ras.area"})


def test_all_samples_count_even_without_questions_and_missing_roles(mini_data, event_overrides):
    from ddagent.data.inventory import build_inventory

    source = next((mini_data / "tasks").glob("*.json"))
    samples = json.loads(source.read_text(encoding="utf-8"))
    samples += [{"sample_id": "synthetic_empty_01", "tasks": []},
                {"sample_id": "synthetic_temporal_01", "input_data": {}, "tasks": [
                    {"trajectory": [], "task_category": "Synthetic temporal", "task_category_code": "T4"}]}]
    source.write_text(json.dumps(samples), encoding="utf-8")
    rows, summary = build_inventory(mini_data, event_overrides)
    assert summary["all_event_count"] == 6
    assert len(rows) == 8
    assert next(r for r in rows if r["sample_id"] == "synthetic_temporal_01")["pre_format"] is None


def test_inventory_qualifies_nested_tool_alias_and_terminal_reduction(mini_data, event_overrides):
    from pathlib import Path

    from ddagent.data.inventory import build_inventory

    fixture = json.loads((Path(__file__).parents[1] / "fixtures/inventory_shapes.json").read_text(encoding="utf-8"))
    source = mini_data / "tasks/t1_perception_and_assessment.json"
    samples = json.loads(source.read_text(encoding="utf-8"))
    samples[0]["tasks"][1]["trajectory"] = fixture["cases"]["nested_alias"]
    source.write_text(json.dumps(samples), encoding="utf-8")
    rows, summary = build_inventory(mini_data, event_overrides)
    row = next(r for r in rows if r["question_id"].endswith("synthetic_alpha_01_task1"))
    assert row["qualifying"] and row["n_steps"] == 3
    assert row["tools"] == "seg.building_damage|ras.area|ras.area"
    assert summary["qualifying_questions"] == 7
