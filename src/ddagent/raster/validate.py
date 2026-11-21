"""Bounded-memory mask statistics and validation, including valid empty masks."""

import warnings
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window


def mask_stats(path: str | Path) -> dict:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(Path(path)) as src:
            if src.count != 1:
                raise ValueError("mask must have exactly one band")
            dtype = src.dtypes[0]
            histogram = np.zeros(256, dtype=np.int64)
            unique = set()
            nonzero = 0
            for row in range(0, src.height, 1024):
                for col in range(0, src.width, 1024):
                    array = src.read(1, window=Window(col, row, min(1024, src.width - col),
                                                      min(1024, src.height - row)))
                    nonzero += int(np.count_nonzero(array))
                    if dtype == "uint8":
                        histogram += np.bincount(array.ravel(), minlength=256)
                    else:
                        unique.update(np.unique(array).tolist())
            values = np.flatnonzero(histogram).tolist() if dtype == "uint8" else sorted(unique)
            return {"shape": [src.height, src.width], "dtype": dtype, "value_set": values, "nonzero": nonzero}


def validate_mask(path: str | Path, expected_shape: tuple[int, int] | list[int],
                  allowed_values: Iterable[int]) -> list[str]:
    try:
        stats = mask_stats(path)
    except (OSError, ValueError) as exc:
        return [f"unreadable mask: {exc}"]
    issues = []
    if stats["shape"] != list(expected_shape):
        issues.append(f"shape {stats['shape']} differs from {list(expected_shape)}")
    if stats["dtype"] != "uint8":
        issues.append(f"dtype {stats['dtype']} must be uint8")
    if not set(stats["value_set"]).issubset(set(allowed_values)):
        issues.append(f"mask contains disallowed values: {stats['value_set']}")
    return issues
