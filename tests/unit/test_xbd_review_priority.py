import json
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import Polygon, box

from ddagent.eval import xbd_review_priority as priority
from ddagent.eval.xbd_accuracy import Building


def test_building_footprint_includes_background_and_respects_n09_threshold_and_ties():
    mask = np.array([[3, 1, 2, 0, 0, 0, 0, 0, 0, 0]], dtype=np.uint8)
    scores = np.array([[0.6, 0.3, 0.7, 0.5, 0.9, 1, 1, 1, 1, 1]], dtype=np.float32)
    buildings = [
        Building(2, box(0, 0, 10, 1)),  # Exactly 30%, 3-way tie votes for destroyed.
        Building(2, box(2, 0, 10, 1)),  # One detected out of eight.
        Building(0, box(0, 0, 1, 1)),
        Building(1, box(0.0, 0.0, 0.1, 0.1)),
        Building(1, box(0, 0, 1, 1)),  # Independent overlapping footprint.
    ]
    rows = list(priority.building_rows(mask, scores, buildings))
    assert [row["building_ordinal"] for row in rows] == [1, 2, 5]
    assert [row["error_kind"] for row in rows] == [None, "FN", "FP"]
    assert [row["footprint_pixels"] for row in rows] == [10, 8, 1]
    assert rows[0]["confidence"] == pytest.approx(float(scores.mean(dtype=np.float64)))


def test_footprint_holes_are_excluded():
    poly = Polygon(box(0, 0, 3, 3).exterior.coords, [box(1, 1, 2, 2).exterior.coords])
    scores = np.ones((3, 3))
    scores[1, 1] = 0.25
    (row,) = priority.building_rows(np.zeros((3, 3), np.uint8), scores, [Building(1, poly)])
    assert row["footprint_pixels"] == 8 and row["confidence"] == 1


def test_coverage_ranking_ties_auroc_and_budget_rounding():
    source = [
        {"tile": "b" if i == 1 else "a", "building_ordinal": i, "footprint_pixels": 12 - i,
         "confidence": min(i, 2) / 10, "is_error": i in (0, 3)} for i in range(11)
    ]
    ranked, result = priority.ranked_metrics(source[::-1])
    assert [r["building_ordinal"] for r in ranked] == list(range(11))
    assert [r["area_rank"] for r in ranked] == list(range(11, 0, -1))
    assert [result["budgets"][p]["reviewed"] for p in ("10", "20")] == [2, 3]
    assert result["budgets"]["20"]["confidence_coverage"] == 0.5
    assert result["budgets"]["20"]["area_coverage"] == 0.0
    assert result["budgets"]["20"]["random_expected_coverage"] == 0.2
    # First error beats all 9 correct buildings; second ties 8 and loses to 1.
    assert result["auroc"] == pytest.approx((9 + 4) / 18)
    _, no_errors = priority.ranked_metrics([dict(source[0], is_error=False)])
    assert no_errors["auroc"] is None and no_errors["budgets"]["20"]["confidence_coverage"] is None


@pytest.mark.parametrize("complete,mismatches", [(False, 0), (True, 1), (True, False)])
def test_failed_pixel_gate_stops_before_confidence_is_opened(tmp_path, monkeypatch, complete, mismatches):
    tile = priority.ScoringTile("a", "synthetic", Path("unused"), "mask-sha", "label-sha", [], [])
    monkeypatch.setattr(priority, "reproduce_n09", lambda *_: ([tile], {}))
    gate = tmp_path / "gate.json"
    gate.write_text(json.dumps({"complete": complete, "tiles": [
        {"tile": "a", "main": True, "mask_sha256": "mask-sha", "argmax_mismatch_pixels": mismatches}
    ]}), encoding="utf-8")
    with pytest.raises(priority.ReproductionError):
        priority.evaluate_priority(tmp_path, tmp_path, gate)
