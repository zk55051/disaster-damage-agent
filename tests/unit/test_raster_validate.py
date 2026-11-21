"""Mask validity is separate from whether the target area is empty."""

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from ddagent.raster.validate import mask_stats, validate_mask

ROOT = Path(__file__).resolve().parents[1] / "fixtures/rasters"


@pytest.mark.parametrize("suffix", ["tif", "png"])
def test_stats_and_valid_mask(suffix):
    path = ROOT / f"mask_0123.{suffix}"
    stats = mask_stats(path)
    assert stats == {"shape": [64, 64], "dtype": "uint8", "value_set": [0, 1, 2, 3], "nonzero": 756}
    assert validate_mask(path, (64, 64), {0, 1, 2, 3}) == []


def test_empty_bad_values_wrong_shape_and_unreadable(tmp_path):
    zero = ROOT / "mask_zero.tif"
    assert mask_stats(zero)["nonzero"] == 0
    assert validate_mask(zero, (64, 64), {0, 1, 2, 3}) == []
    assert any("values" in p for p in validate_mask(ROOT / "mask_bad_values.tif", (64, 64), {0, 1, 2, 3}))
    assert any("shape" in p for p in validate_mask(zero, (48, 48), {0, 1, 2, 3}))
    assert validate_mask(tmp_path / "missing", (64, 64), {0})
    assert validate_mask(ROOT / "pre_opt.tif", (64, 64), {0})


def test_blockwise_non_uint8_stats_and_dtype_rejection(tmp_path):
    array = np.zeros((2050, 1030), dtype=np.uint16)
    array[1023:1026, 1023:1026] = 1024
    path = tmp_path / "large.tif"
    with rasterio.open(path, "w", driver="GTiff", height=2050, width=1030, count=1, dtype="uint16",
                       transform=from_origin(10, 10, 1, 1)) as dst:
        dst.write(array, 1)
    assert mask_stats(path) == {"shape": [2050, 1030], "dtype": "uint16", "value_set": [0, 1024], "nonzero": 9}
    assert any("dtype" in p for p in validate_mask(path, (2050, 1030), {0, 1024}))
