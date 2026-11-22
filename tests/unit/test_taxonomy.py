"""Each attribution and precedence over every later matching condition."""

import pytest

from ddagent.eval.taxonomy import classify_error

BASE = {"official_score": 0., "state": "closed", "error": None, "has_submission": True,
    "unsupported_fields": 0, "field_scores": {"x": 0.}, "rgold_field_scores": {"x": 1.},
    "reference_match": {"x": 0.}, "gold_tools": {"seg.building_damage", "ras.area"},
    "executed_tools": {"seg.building_damage", "ras.area"}, "parameter_mismatch": False}


@pytest.mark.parametrize("changes,expected", [
    ({"state": "infra_aborted"}, "infra"), ({"error": "missing_run"}, "infra"),
    ({"state": "expired"}, "timeout"), ({"has_submission": False}, "timeout"),
    ({"unsupported_fields": 1}, "fake_success"),
    ({"rgold_field_scores": {"x": .5}, "reference_match": {"x": 1}}, "perception"),
    ({"executed_tools": {"seg.building_damage"}}, "planning"),
    ({"parameter_mismatch": True}, "parameter"), ({}, "other"),
    ({"official_score": 1, "error": "bad"}, None), ({"official_score": None}, None),
    # R-gold perfect, or matching an unrelated correct field, cannot attribute perception.
    ({"reference_match": {"x": 1}}, "other"),
    ({"field_scores": {"x": 1, "y": 0}, "rgold_field_scores": {"x": 0, "y": 0}, "reference_match": {"x": 1, "y": 0}}, "other"),
])
def test_each_category(changes, expected):
    assert classify_error(**{**BASE, **changes}) == expected


@pytest.mark.parametrize("first,expected", [
    ({"error": "failure"}, "infra"), ({"state": "expired"}, "timeout"),
    ({"has_submission": False}, "timeout"), ({"unsupported_fields": 1}, "fake_success"),
    ({"rgold_field_scores": {"x": 0}, "reference_match": {"x": 1}}, "perception"),
])
def test_earlier_category_wins_over_planning_and_parameter(first, expected):
    assert classify_error(**{**BASE, "executed_tools": set(), "parameter_mismatch": True, **first}) == expected
