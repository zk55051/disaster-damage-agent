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


def test_source_reduction_shape_matches_official_flattening():
    from dora.evaluation import _flatten_trajectory

    from ddagent.data.dora_compat import iter_steps

    nodes = [{"call": "calc.div", "args": {"a": 8, "b": 2}},
             {"call": "tool.reduce", "args": {"values": [], "field": "value"}}]
    assert list(iter_steps(nodes)) == _flatten_trajectory(nodes)


def test_source_tool_loop_accepts_nested_tool_alias(tmp_path, monkeypatch):
    import importlib
    import json
    import sys

    from tests.dora.test_fake_matches_real import real_function

    monkeypatch.setattr(sys, "argv", ["x", "--temp_dir", str(tmp_path / "native")])
    analysis = importlib.import_module("dora.tools.analysis")
    result = json.loads(real_function(analysis.tool_loop)(
        calls=[{"tool": "calc.div", "args": {"a": 8, "b": 2}}], loop_over=[{}], show_progress=False))
    assert result == [{"item": {}, "last_obs": {"tool": "calc.div", "ratio": 4.0, "a": 8.0, "b": 2.0}}]
