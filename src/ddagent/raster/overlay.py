"""Deterministic RGB damage-mask overlays for evidence previews."""

import math
from pathlib import Path

import numpy as np
from PIL import Image

from ddagent.raster.validate import validate_mask

COLORS = np.array([[0, 0, 0], [0, 255, 0], [255, 165, 0], [255, 0, 0]], dtype=np.uint8)


def render_scene_preview(source: str | Path, out_png: str | Path, max_side: int = 1024) -> None:
    """Bounded RGB display derivative; source bytes and analysis grid stay intact."""
    if type(max_side) is not int or max_side <= 0:
        raise ValueError("max_side must be a positive integer")
    with Image.open(source) as image:
        rgb = image.convert("RGB")
    try:
        rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        rgb.save(out_png, format="PNG")
    finally:
        rgb.close()


def render_overlay(pre_path: str | Path, mask_path: str | Path, out_png: str | Path,
                   max_side: int = 2048, alpha: float = 0.45) -> None:
    if isinstance(max_side, bool) or not isinstance(max_side, int) or max_side <= 0:
        raise ValueError("max_side must be a positive integer")
    if not math.isfinite(alpha) or not 0 <= alpha <= 1:
        raise ValueError("alpha must be between 0 and 1")
    with Image.open(pre_path) as src:
        pre = src.convert("RGB")
    try:
        issues = validate_mask(mask_path, (pre.height, pre.width), {0, 1, 2, 3})
        if issues:
            raise ValueError("; ".join(issues))
        with Image.open(mask_path) as src:
            mask = src.copy()
        try:
            pre.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            resized = mask.resize(pre.size, Image.Resampling.NEAREST)
            try:
                labels = np.asarray(resized)
                pixels = np.array(pre)
                selected = labels != 0
                pixels[selected] = ((1 - alpha) * pixels[selected] + alpha * COLORS[labels[selected]]).astype(np.uint8)
                output = Path(out_png)
                output.parent.mkdir(parents=True, exist_ok=True)
                with Image.fromarray(pixels) as image:
                    image.save(output, format="PNG")
            finally:
                resized.close()
        finally:
            mask.close()
    finally:
        pre.close()
