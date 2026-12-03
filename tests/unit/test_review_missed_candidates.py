import numpy as np
import pytest
from PIL import Image

from ddagent.hashing import sha256_file_uncached
from ddagent.product import confidence, review_confidence
from ddagent.product.cases import WEIGHT, RegisteredCase
from ddagent.product.review import Inventory


def test_thresholds_valid_pixels_and_true_centroid():
    residual = np.full((8, 12), .50, np.float32)
    mask = np.zeros(residual.shape, dtype=np.uint8)
    valid = np.ones(residual.shape, dtype=bool)
    residual[0:5, 1] = .30
    residual[4, 1:6] = .30  # 9 m² L shape; box centre differs from centroid.
    residual[0:3, 8:11] = .40
    mask[0, 8] = 1
    residual[5:8, 8:11] = .45
    valid[5, 8] = False
    count, rows = review_confidence._missed_candidates(residual, mask, valid, 1)
    assert count == len(rows) == 1
    row = rows[0]
    assert row["bbox"] == [1, 0, 6, 5]
    assert row["centroid_px"] == pytest.approx([19 / 9, 26 / 9])
    assert (row["key"], row["pixels"], row["area_m2"]) == ("missed-1", 9, 9)
    assert row["mean_residual"] == pytest.approx(.30)
    with pytest.raises(ValueError, match="有效域"):
        review_confidence._missed_candidates(residual, mask, valid[:3], 1)


def test_ranking_limit_footprint_units_and_corner_contacts():
    residual = np.zeros((9, 40), dtype=np.float32)
    for idx, strength in enumerate([.31, .41, .46, .46, .47, .48, .49]):
        residual[:3, 5 * idx:5 * idx + 3] = strength
    mask = np.zeros(residual.shape, np.uint8)
    valid = np.ones_like(mask, dtype=bool)
    count, rows = review_confidence._missed_candidates(residual, mask, valid, 1)
    assert count == 7
    assert [r["bbox"][0] for r in rows] == [30, 25, 20, 10, 15]
    assert [r["rank"] for r in rows] == [1, 2, 3, 4, 5]
    assert review_confidence._missed_candidates(residual, mask, valid, .5) == (0, [])
    residual.fill(0)
    residual[:2, :2] = .4
    residual[2:4, 2:4] = .4
    assert review_confidence._missed_candidates(residual, mask, None, 1) == (0, [])


def test_verified_native_mask_existing_scores_and_cache_identity(tmp_path, monkeypatch):
    from ddagent.product import preprocess

    public = tmp_path / "old-case" / "public"
    (public / "images").mkdir(parents=True)
    (public / "checkpoints").mkdir()
    weights = public / "checkpoints" / WEIGHT
    weights.write_bytes(b"fixture")
    for role in ("pre", "post"):
        Image.new("RGB", (7, 5), (50, 50, 50)).save(public / "images" / (role + ".png"))
    case = RegisteredCase("case-" + "a" * 32, "fixture", "unit", "optical", 1., public,
                          "pre.png", "post.png", "manifest", sha256_file_uncached(weights), False)
    grid = np.zeros((5, 7), np.int32)
    grid[:, 6] = 1
    inv = Inventory({"case_id": case.case_id, "mask_sha256": "native-fixture"}, 1.,
                    {"2-0": {"serial": 1, "level": 2, "pixels": 5}}, grid)
    assert review_confidence.load_review_confidence(case, inv) is None
    probs = np.zeros((4, 5, 7), dtype=np.float32)
    probs[0] = 1
    probs[0, :3, :3], probs[1, :3, :3] = .6, .4
    probs[0, :, 6], probs[2, :, 6] = .22, .78
    orig = confidence.publish_probabilities(case, confidence.confidence_identity(case), probs, "cpu")
    old = confidence.load_region_confidence(case, inv)
    data = review_confidence.load_review_confidence(case, inv)
    assert data["scores"] == old
    assert data["missed_candidate_count"] == 1
    assert set(inv.regions) == {"2-0"}
    assert data["probabilities_sha256"] == orig["probabilities_sha256"]
    assert data["probability_identity"] == orig["identity"]
    assert data["mask_sha256"] == "native-fixture"
    monkeypatch.setattr(preprocess, "read_valid_mask", lambda case: np.zeros((5, 7), dtype=bool))
    assert review_confidence.load_review_confidence(case, inv)["missed_candidate_count"] == 0
    inv.grid[0, 0] = 1
    with pytest.raises(confidence.PixelMismatch) as mismatch:
        review_confidence.load_review_confidence(case, inv)
    assert mismatch.value.pixels == 1
