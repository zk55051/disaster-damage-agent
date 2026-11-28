"""Synthetic checks for the locked N09 pixel and building metrics."""

import ast
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import box

from ddagent.eval.xbd_accuracy import Building, intervals, point_estimates, score_tile


def test_overlap_and_unknown_on_both_sides_of_damage_metrics():
    buildings = [Building(0, box(0, 0, 4, 1)), Building(2, box(1, 0, 3, 1)), Building(4, box(2, 0, 3, 1))]
    mask = np.array([[3, 2, 3, 3]], dtype=np.uint8)
    stats = score_tile(mask, list(reversed(buildings)), 0.8, 0.5)
    assert stats == score_tile(mask, buildings, 0.8, 0.5)
    assert stats["localization"] == [[0, 0], [0, 4]]
    assert stats["classes"]["main"][2][2] == stats["classes"]["main"][3][3] == 1
    assert stats["classes"]["sensitivity"][1][2] == 1
    assert stats["unknown_only_pixels"] == stats["masked_pred_pixels"] == 2
    assert stats["unknown_buildings"] == 1 and stats["eligible"] == 2
    assert stats["full_product_area_m2"] == pytest.approx(4 * 0.8**2)
    assert stats["area_error_m2"] == pytest.approx(
        stats["reference_scale_error_m2"] + stats["scale_error_m2"]
    )


def test_inclusive_detection_and_high_tie_vote():
    mask = np.array([[1, 2, 3, 0, 0, 0, 0, 0, 0, 0]], dtype=np.uint8)
    damaged = [Building(3, box(0, 0, 10, 1))]
    stats = score_tile(mask, damaged, 0.8, None)
    assert stats["binary"]["30"] == [[0, 0], [0, 1]]
    assert stats["binary"]["50"] == [[0, 0], [1, 0]]
    assert stats["binary"]["10"] == [[0, 0], [0, 1]]
    assert stats["area_error_m2"] is None and stats["pixel_error"] == -8


def test_empty_or_all_zero_mask_keeps_real_denominators():
    mask = np.zeros((3, 3), dtype=np.uint8)
    empty = score_tile(mask, [], 1, 1)
    assert empty["buildings"] == 0 and empty["regions"] == [0, 0, 0]
    assert point_estimates([empty])["points"]["M1"] is None
    missed = score_tile(mask, [Building(4, box(0, 0, 3, 3)), Building(1, box(4, 4, 5, 5))], 1, 1)
    assert missed["zero_footprint"] == 1 and missed["eligible"] == 1
    assert point_estimates([missed])["points"]["M2"] == 0
    assert missed["area_error_m2"] == -9
    fp = score_tile(np.ones((3, 3), dtype=np.uint8), [], 1, 1)
    assert fp["localization"] == [[0, 9], [0, 0]]


def test_bootstrap_multiplicities_and_undefined_replicates():
    rows = []
    for i, predicted in enumerate((2, 0, 0, 2)):
        row = score_tile(
            np.full((2, 2), predicted, dtype="uint8"), [Building(2, box(0, 0, 2, 2))] if i < 3 else [], 1, 1
        )
        rows.append(dict(row, tile=f"block{i}", event=("east" if i < 2 else "west")))
    for unit in ("tile", "event"):
        ci = intervals(rows, unit, 20261127, 1000)
        assert ci == intervals(list(reversed(rows)), unit, 20261127, 1000)
        assert ci["M1"]["defined"] == 1000
        assert 0 <= ci["M2"]["ci95"][0] <= ci["M2"]["ci95"][1] <= 1
    assert intervals(rows, "tile", 20261127, 1000)["M2"]["defined"] < 1000


def test_no_online_xbd_eval_or_private_root_dependency():
    package = Path(__file__).resolve().parents[2] / "src/ddagent"
    for group in ("gateway", "dora_bridge", "agent", "agentarts", "product", "guards", "ledger"):
        for path in (package / group).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            assert (
                "xbd_dev_root" not in source and "xbd_prepare" not in source and "xbd_accuracy" not in source
            )
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith("ddagent.eval")
                elif isinstance(node, ast.Import):
                    assert not any(a.name.startswith("ddagent.eval") for a in node.names)
