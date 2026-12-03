from types import SimpleNamespace

import numpy as np
import pytest

from ddagent.product.report_views import report_view


@pytest.mark.parametrize(("lamp", "fast", "field"), [("green", 1, 1), ("yellow", 0, 2)])
def test_roles_do_not_mix_detected_regions_and_background_candidates(lamp, fast, field):
    damaged = [
        {"key": "2-3", "bbox": [10, 12, 20, 18], "centroid_px": [14.5, 14.5], "level": 2},
        {"key": "3-0", "bbox": [20, 5, 25, 10], "centroid_px": [22, 7], "level": 3},
    ]
    missed = {"key": "missed-1", "bbox": [4, 3, 8, 7], "centroid_px": [5.5, 4.5]}
    review = {"missed_candidates": [missed], "missed_candidate_count": 8, "scores": {"2-3": .6, "3-0": .9},
              "mask_sha256": "m", "probabilities_sha256": "p"}
    report = {"complete": True, "created_at": "2026-12-01T12:30:00Z", "name": "合成",
              "measurements": {"level_2_count": {"value": 1}, "level_3_count": {"value": 1},
                               "total_damaged_area_m2": {"value": 13.12}}}
    inv = SimpleNamespace(grid=np.zeros((50, 100), dtype=np.uint8), ordered=lambda *_: damaged)
    spatial = {"points": {"2-3": {"wgs84": [120.3, 30.5]}}, "corners_wgs84": [[120, 30], [121, 31]]}
    result = report_view(report, "a"*64, {"status": lamp}, inv, review, damaged, spatial)
    assert [p["mark"] for p in result["markers"]] == ["①", "②", "疑1"]
    first, second, omission = result["markers"]
    assert (first["x"], first["y"], first["w"], first["h"]) == (10, 24, 10, 12)
    assert "120.300000" in first["coordinate"] and "行 7" in second["coordinate"]
    assert omission["kind"] == "missed" and result["missed_count"] == 8
    assert [len(result["dispatch"][k]) for k in ("fast", "field")] == [fast, field]
    for fragment in ("2026-12-01 12:30", "120.0000～121.0000", "13.12", "优先复核 2 处", "8 处疑似漏检", "a"*12):
        assert fragment in result["bulletin"]


def test_incomplete_report_does_not_compose_bulletin_or_dispatch():
    view = report_view({"complete": False}, "digest", None, None, None, None, None)
    assert view["dispatch"] is view["bulletin"] is view["missed_count"] is None
    assert not view["markers"] and not view["spatial"]["georeferenced"]
