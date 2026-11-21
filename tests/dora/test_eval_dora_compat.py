"""Parity against the genuine pinned evaluation.py; fabricated inputs only."""

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.dora


def test_normalizers_constants_and_flattening_match():
    from dora import evaluation as ev

    from ddagent.eval import dora_compat as ours

    assert (ours.TAU_R, ours.TAU_A) == (ev.TAU_R, ev.TAU_A) == (0.2, 1.0)
    for value in [None, True, 123, [2, 3], {"a": 1}, "  ＡＢＣ，路！\n x_Y-2 ", "e\u0301 café"]:
        assert ours.normalize_string(value) == ev.normalize_string(value)
    for value in [None, "", " ras_area(mask_path,classes)", "seg_building_damage", "seg.building_damage()",
                  "tool_loop(calls)", "arbitrary", "one_two_three"]:
        assert ours.normalize_tool_name(value) == ev.normalize_tool_name(value)
    trajectories = [[], [None, "bad", {}, {"name": "ras.area"}],
                    [{"call": "tool_loop(calls)", "args": {"calls": [{"call": "ras.area"}]}},
                     {"call": "tool.reduce"}, {"call": "ras_area(classes)"}, {"call": "ras.area"}]]
    for trajectory in trajectories:
        assert ours._flatten_trajectory(trajectory) == ev._flatten_trajectory(trajectory)


@pytest.mark.parametrize("value", ["synthetic/pre.tif", "images/synthetic/pre.tif",
                                   "checkpoints/synthetic/pre.tif", "images\\synthetic\\pre.tif"])
def test_image_resolution_matches_real_dora(mini_data, value):
    from dora.benchmark import resolve_paths

    from ddagent.data.io import image_relative

    # DORA uses host-native separators. safe_relative additionally accepts
    # Windows dataset spelling on Linux; compare its portable spelling there.
    native = value if os.name == "nt" else value.replace("\\", "/")
    assert (mini_data / image_relative(value)).resolve() == Path(
        resolve_paths(native, mini_data / "images")).resolve()
