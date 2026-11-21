"""Requires installed DORA, uses only fabricated values (Apache-2.0 parity)."""

import pytest

pytestmark = pytest.mark.dora


def test_constants_and_normalization_match_dora():
    from dora import benchmark

    from ddagent.data import dora_compat as ours

    assert ours.TASKS == benchmark.TASKS
    assert ours.PATH_SUFFIXES == benchmark.PATH_SUFFIXES
    for classes in ({}, {"roads": {"10": "a", "11": "b", "12": "c"}}, {"roads": {"1": "x"}}):
        assert ours.normalize_classes_for_tools(classes) == benchmark.normalize_classes_for_tools(classes)


def test_nested_traversal_matches_dora_except_wrappers():
    from dora.agent.mcp_tools import required_tool_names

    from ddagent.data.dora_compat import WRAPPERS, iter_steps

    steps = [{"call": "tool.loop", "args": {"calls": [
        {"call": "seg.building_damage"}, {"call": "ras.area"}, {"call": "ras.area"}]}}]
    expected = required_tool_names({"expected_trajectory": steps}) - WRAPPERS
    assert {s["call"] for s in iter_steps(steps)} == expected
