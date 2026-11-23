"""Event identity and ordered gold-trajectory expansion, synthetic only."""

import copy
import json
from pathlib import Path

import pytest


def test_event_id_rule_and_override():
    from ddagent.data.events import event_id_from_sample

    assert event_id_from_sample("synthetic_alpha_0002", {}) == "synthetic_alpha"
    assert event_id_from_sample("odd", {"odd": "synthetic_delta"}) == "synthetic_delta"
    with pytest.raises(ValueError, match="override"):
        event_id_from_sample("odd", {})


def test_nested_calls_keep_duplicates_and_exclude_wrappers():
    from ddagent.data.dora_compat import iter_steps

    a = {"call": "seg.building_damage", "args": {}}
    b = {"name": "ras.area(mask)", "inputs": {}}
    steps = [a, {"call": "tool.loop", "args": {"calls": [b, a]}}]
    assert [s["call"] for s in iter_steps(steps)] == ["seg.building_damage", "ras.area", "seg.building_damage"]


@pytest.mark.parametrize("case,expected", [
    ("nested_alias", ["seg.building_damage", "ras.area", "ras.area"]),
    ("middle_reduction", ["calc.div", "calc.div"]),
])
def test_planning_inventory_understands_source_shapes_without_mutation(case, expected):
    from ddagent.data.dora_compat import iter_steps

    cases = json.loads((Path(__file__).parents[1] / "fixtures/inventory_shapes.json").read_text(encoding="utf-8"))
    trajectory = cases["cases"][case]
    original = copy.deepcopy(trajectory)
    assert [s["call"] for s in iter_steps(trajectory)] == expected
    assert trajectory == original


@pytest.mark.parametrize("step", [
    {"call": "tool.loop"}, {"call": "tool.loop", "args": {"calls": []}},
    {"call": "tool.loop", "args": {"calls": "invalid"}}, {}, "seg.building_damage",
    {"tool": "ras.area", "args": {}},
    {"call": "tool.reduce", "args": {}},
    {"call": "tool.reduce", "args": {"values": [], "field": "", "calls": None}},
    {"call": "tool.loop", "args": {"calls": [{"tool": 7, "args": {}}]}},
])
def test_malformed_trajectory_is_never_silently_dropped(step):
    from ddagent.data.dora_compat import iter_steps

    with pytest.raises(ValueError):
        list(iter_steps([step]))
