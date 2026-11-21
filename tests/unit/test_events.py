"""Event identity and ordered gold-trajectory expansion, synthetic only."""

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


@pytest.mark.parametrize("step", [
    {"call": "tool.loop"}, {"call": "tool.loop", "args": {"calls": []}},
    {"call": "tool.loop", "args": {"calls": "invalid"}}, {}, "seg.building_damage",
])
def test_malformed_trajectory_is_never_silently_dropped(step):
    from ddagent.data.dora_compat import iter_steps

    with pytest.raises(ValueError):
        list(iter_steps([step]))
