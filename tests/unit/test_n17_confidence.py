import dataclasses
import sys
from types import ModuleType

import numpy as np
import pytest
from PIL import Image

from ddagent.hashing import sha256_file_uncached
from ddagent.product import confidence
from ddagent.product.cases import WEIGHT, RegisteredCase
from ddagent.product.review import Inventory


@pytest.fixture
def inputs(tmp_path):
    root = tmp_path / "case" / "public"
    (root / "images").mkdir(parents=True)
    (root / "checkpoints").mkdir()
    weight = root / "checkpoints" / WEIGHT
    weight.write_bytes(b"model")
    for name in ("pre", "post"):
        Image.new("RGB", (3, 2)).save(root / "images" / (name + ".png"))
    case = RegisteredCase("case-" + "0" * 32, "demo", "fixture", "optical", .8, root,
                          "pre.png", "post.png", "manifest", sha256_file_uncached(weight), False)
    grid = np.array([[0, 1, 1], [0, 2, 2]], dtype=np.int32)
    regions = {"2-0": {"serial": 1, "level": 2, "pixels": 2}, "3-0": {"serial": 2, "level": 3, "pixels": 2}}
    inv = Inventory({"case_id": case.case_id}, .8, regions, grid)
    probs = np.zeros((4, 2, 3), dtype=np.float32)
    probs[0] = [[1, .20, .25], [1, .26, .35]]
    probs[2, 0, 1:] = [.8, .75]
    probs[3, 1, 1:] = [.74, .65]
    return case, inv, probs


@pytest.mark.parametrize(("value", "band"), [(0, "低"), (.59999, "低"), (.6, "中"), (.79999, "中"), (.8, "高"), (1, "高")])
def test_band_boundaries(value, band):
    assert confidence.confidence_band(value) == band


def test_real_footprints_use_all_pixels_and_check_entire_grid(inputs):
    case, inv, probs = inputs
    assert confidence.load_region_confidence(case, inv) is None
    confidence.publish_probabilities(case, confidence.confidence_identity(case), probs, "cpu")
    assert confidence.load_region_confidence(case, inv) == pytest.approx({"2-0": .775, "3-0": .695})
    inv.grid[0, 0] = 1
    with pytest.raises(confidence.PixelMismatch) as failure:
        confidence.load_region_confidence(case, inv)
    assert failure.value.pixels == 1


@pytest.mark.parametrize("change", ["pre", "post", "weights", "code", "contents"])
def test_cache_invalidated_by_source_or_tampering(inputs, change, monkeypatch):
    case, inv, probs = inputs
    identity = confidence.confidence_identity(case)
    row = confidence.publish_probabilities(case, identity, probs, "cpu")
    if change in {"pre", "post"}:
        Image.new("RGB", (3, 2), (2, 8, 19)).save(case.public_root / "images" / (change + ".png"))
    elif change == "weights":
        weights = case.public_root / "checkpoints" / WEIGHT
        weights.write_bytes(b"changed model")
        case = dataclasses.replace(case, weight_sha256=sha256_file_uncached(weights))
    elif change == "code":
        monkeypatch.setattr(confidence, "MODEL_CODE_SHA", "new-version")
    else:
        path = case.public_root.parent / "confidence" / ("probabilities-" + row["probabilities_sha256"] + ".npy")
        path.write_bytes(b"different")
        with pytest.raises(ValueError, match="校验失败"):
            confidence.load_region_confidence(case, inv)
        return
    assert confidence.load_region_confidence(case, inv) is None


def test_cli_backfill_is_cpu_only_and_rejects_mismatch_before_publishing(inputs, tmp_path, monkeypatch):
    case, _, probs = inputs
    devices = []
    def predict(model, pre, post, device, scratch):
        devices.append(device)
        return probs
    worker = ModuleType("ddagent.product.dora_compat")
    worker.building_probabilities = predict
    monkeypatch.setitem(sys.modules, worker.__name__, worker)
    monkeypatch.setattr(confidence, "load_fixed_model", lambda *_: object())
    path = tmp_path / "original.png"
    Image.fromarray(np.zeros((2, 3), dtype=np.uint8)).save(path)
    with pytest.raises(confidence.PixelMismatch) as failure:
        confidence.compute_case_confidence(case, mask_path=path)
    assert failure.value.pixels == 4
    assert not (case.public_root.parent / "confidence").exists()
    Image.fromarray(probs.argmax(axis=0).astype(np.uint8)).save(path)
    assert confidence.compute_case_confidence(case, mask_path=path)["device"] == "cpu"
    assert confidence.compute_case_confidence(case, mask_path=path)["device"] == "cpu"
    assert devices == ["cpu", "cpu"]
