"""Overlay colors, spatial alignment and strict mask input checks."""

import numpy as np
import pytest
from PIL import Image

from ddagent.raster.overlay import render_overlay


def test_colors_background_and_alpha(tmp_path):
    pre = tmp_path / "pre.png"
    mask = tmp_path / "mask.png"
    Image.new("RGB", (4, 1), (100, 100, 100)).save(pre)
    Image.fromarray(np.array([[0, 1, 2, 3]], dtype=np.uint8)).save(mask)
    output = tmp_path / "nested/overlay.png"
    render_overlay(pre, mask, output, alpha=0.5)
    with Image.open(output) as img:
        assert img.format == "PNG"
        assert list(img.get_flattened_data()) == [(100, 100, 100), (50, 177, 50), (177, 132, 50), (177, 50, 50)]


def test_resize_keeps_ratio_and_nearest_labels(tmp_path):
    pre, mask = tmp_path / "pre.png", tmp_path / "mask.png"
    Image.new("RGB", (80, 40)).save(pre)
    values = np.ones((40, 80), dtype=np.uint8)
    values[:, 40:] = 3
    Image.fromarray(values).save(mask)
    output = tmp_path / "out.png"
    render_overlay(pre, mask, output, max_side=20, alpha=1)
    with Image.open(output) as img:
        assert img.size == (20, 10)
        assert set(img.get_flattened_data()) == {(0, 255, 0), (255, 0, 0)}


@pytest.mark.parametrize("case", ["shape", "values", "bands", "alpha", "max_side"])
def test_invalid_input_fails(tmp_path, case):
    pre, mask = tmp_path / "pre.png", tmp_path / "mask.png"
    Image.new("RGB", (8, 4)).save(pre)
    Image.new("RGB" if case == "bands" else "L", (4, 4) if case == "shape" else (8, 4),
              7 if case == "values" else 0).save(mask)
    with pytest.raises(ValueError):
        render_overlay(pre, mask, tmp_path / "out.png", alpha=2 if case == "alpha" else 0.45,
                       max_side=0 if case == "max_side" else 2048)
    assert not (tmp_path / "out.png").exists()
