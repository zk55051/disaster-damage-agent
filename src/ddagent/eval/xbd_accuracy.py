"""Offline xBD scoring on the original post-image pixel grid."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from affine import Affine
from rasterio.features import rasterize
from scipy.ndimage import label
from shapely import from_wkt
from shapely.errors import GEOSException
from shapely.geometry.base import BaseGeometry

DAMAGE_CLASSES = ("un-classified", "no-damage", "minor-damage", "major-damage", "destroyed")


class AnnotationError(ValueError):
    """Safe, aggregate diagnostic; annotation values never enter the message."""


@dataclass(frozen=True)
class Building:
    severity: int
    footprint: BaseGeometry


def read_buildings(path: Path) -> tuple[list[Building], dict]:
    """Check original polygon validity before rasterization or scoring."""
    doc = json.loads(path.read_bytes())
    buildings = []
    for feature in doc["features"]["xy"]:
        props = feature["properties"]
        if props["feature_type"] != "building":
            continue
        if props.get("subtype") not in DAMAGE_CLASSES:
            raise AnnotationError("unknown_building_class")
        try:
            poly = from_wkt(feature["wkt"])
        except (TypeError, GEOSException):
            raise AnnotationError("invalid_geometry") from None
        if poly.geom_type not in {"Polygon", "MultiPolygon"} or poly.is_empty or not poly.is_valid:
            raise AnnotationError("invalid_geometry")
        buildings.append(Building(DAMAGE_CLASSES.index(props["subtype"]), poly))
    return buildings, doc["metadata"]


def _footprint_window(poly: BaseGeometry, height: int, width: int):
    left, top, right, bottom = poly.bounds
    x0, y0 = max(0, math.floor(left)), max(0, math.floor(top))
    x1, y1 = min(width, math.ceil(right)), min(height, math.ceil(bottom))
    if x0 >= x1 or y0 >= y1:
        return None
    window = (slice(y0, y1), slice(x0, x1))
    pixels = rasterize(
        [poly],
        out_shape=(y1 - y0, x1 - x0),
        transform=Affine.translation(x0, y0),
        all_touched=False,
        dtype="uint8",
    ).astype(bool)
    return window, pixels


def score_tile(
    mask: np.ndarray, buildings: list[Building], declared_m: float | None, metadata_m: float | None
) -> dict:
    """Produce sufficient statistics, never per-building records."""
    if mask.ndim != 2 or mask.dtype.kind not in "ui" or not np.isin(mask, (0, 1, 2, 3)).all():
        raise ValueError("invalid prediction mask")
    height, width = mask.shape
    # 0 background, 1 unknown, 2 intact, 3 minor, 4 major, 5 destroyed.
    truth = np.zeros(mask.shape, dtype=np.uint8)
    binary = {p: np.zeros((2, 2), dtype=np.int64) for p in (10, 30, 50)}
    zero_pixels = unknown = eligible = 0
    for building in buildings:
        severity = building.severity
        window = _footprint_window(building.footprint, height, width)
        if severity == 0:
            unknown += 1
        if window is None or not window[1].any():
            zero_pixels += 1
            continue
        slices, pixels = window
        target = truth[slices]
        target[pixels] = np.maximum(target[pixels], severity + 1)
        if severity == 0:
            continue
        eligible += 1
        votes = np.bincount(mask[slices][pixels], minlength=4)
        detected = int(sum(votes[1:]))
        # Reversed order gives the higher severity exactly on a tie.
        winner = 3 - int(np.argmax(votes[:0:-1]))
        damaged = int(severity >= 2)
        for threshold, cm in binary.items():
            assigned_damage = int(detected * 100 >= threshold * int(votes.sum()) and winner >= 2)
            cm[damaged, assigned_damage] += 1
    predicted = mask != 0
    actual = truth != 0
    loc = np.bincount((actual.astype("int16") * 2 + predicted).ravel(), minlength=4).reshape(2, 2)
    valid = truth != 1
    matrices = {}
    for name, mapping in (("main", (0, 0, 1, 2, 2, 3)), ("sensitivity", (0, 0, 1, 1, 2, 3))):
        classes = np.asarray(mapping, dtype=np.int16)[truth[valid]]
        counts = np.bincount(classes * 4 + mask[valid], minlength=16)
        matrices[name] = counts.reshape(4, 4).tolist()
    p, t = int(np.sum(valid & (mask >= 2))), int(np.sum(truth >= 3))

    def square(gsd):
        return gsd**2 if gsd is not None and math.isfinite(gsd) and gsd > 0 else None

    d2, g2 = square(declared_m), square(metadata_m)
    error = p * d2 - t * g2 if d2 is not None and g2 is not None else None
    by_level = [int(label(mask == i)[1]) for i in (1, 2, 3)]  # DORA ras.vectorize uses 4-connectivity.
    return {
        "buildings": len(buildings),
        "eligible": eligible,
        "unknown_buildings": unknown,
        "zero_footprint": zero_pixels,
        "localization": loc.tolist(),
        "binary": {str(k): v.tolist() for k, v in binary.items()},
        "classes": matrices,
        "regions": by_level,
        "region_minus_buildings": sum(by_level) - len(buildings),
        "damaged_pred_pixels": p,
        "damaged_ref_pixels": t,
        "pixel_error": p - t,
        "unknown_only_pixels": int(np.sum(~valid)),
        "masked_pred_pixels": int(np.sum(~valid & (mask >= 2))),
        "full_product_area_m2": int(np.sum(mask >= 2)) * d2 if d2 is not None else None,
        "declared_scale_pixel_error_m2": (p - t) * d2 if d2 is not None else None,
        "abs_declared_scale_pixel_error_m2": abs(p - t) * d2 if d2 is not None else None,
        "abs_pixel_error": abs(p - t),
        "reference_area_m2": t * g2 if g2 is not None else None,
        "reference_scale_error_m2": (p - t) * g2 if g2 is not None else None,
        "scale_error_m2": p * (d2 - g2) if error is not None else None,
        "area_error_m2": error,
        "abs_area_error_m2": abs(error) if error is not None else None,
    }


def _ratio(numerator: np.ndarray, denominator: np.ndarray) -> np.ndarray:
    return np.divide(
        numerator, denominator, out=np.full_like(numerator, np.nan, dtype=float), where=denominator != 0
    )


def _values(rows: list[dict], weights: np.ndarray) -> dict[str, np.ndarray]:
    """Recompute each statistic for each row of tile multiplicities."""

    def matrices(values):
        a = np.asarray(values)
        return (weights @ a.reshape(len(rows), -1)).reshape((-1, *a.shape[1:]))

    def f1(cm, level):
        return _ratio(2 * cm[:, level, level], cm[:, level, :].sum(1) + cm[:, :, level].sum(1))

    loc = f1(matrices([r["localization"] for r in rows]), 1)
    result = {"M1": loc}
    for threshold in ("10", "30", "50"):
        result["M2" if threshold == "30" else f"M2_threshold_{threshold}"] = f1(
            matrices([r["binary"][threshold] for r in rows]), 1
        )
    for key in (
        "area_error_m2",
        "abs_area_error_m2",
        "reference_scale_error_m2",
        "scale_error_m2",
        "declared_scale_pixel_error_m2",
        "abs_declared_scale_pixel_error_m2",
        "abs_pixel_error",
        "pixel_error",
        "region_minus_buildings",
    ):
        data = np.array([r[key] for r in rows], dtype=float)
        valid = np.isfinite(data)
        result[key] = _ratio(weights @ np.nan_to_num(data), weights @ valid.astype(float))
    for key in ("main", "sensitivity"):
        cm = matrices([r["classes"][key] for r in rows])
        fs = np.stack([f1(cm, i) for i in (1, 2, 3)])
        for i in range(3):
            result[f"{key}_F1_{i + 1}"] = fs[i]
        with np.errstate(divide="ignore", invalid="ignore"):
            harmonic = 3 / np.sum(1 / fs, axis=0)
        result[f"{key}_composite"] = 0.3 * loc + 0.7 * harmonic
    return result


def point_estimates(rows: list[dict]) -> dict:
    if not rows:
        raise ValueError("empty cohort")
    values = _values(rows, np.ones((1, len(rows)), dtype=np.int64))
    points = {k: float(v[0]) if np.isfinite(v[0]) else None for k, v in values.items()}
    return {
        "tiles": len(rows),
        "buildings": sum(r["buildings"] for r in rows),
        "eligible": sum(r["eligible"] for r in rows),
        "points": points,
        "M3_valid_tiles": sum(r["area_error_m2"] is not None for r in rows),
        "confusion": {
            k: np.sum([r["classes"][k] for r in rows], axis=0).tolist() for k in ("main", "sensitivity")
        },
        "M2_confusion": np.sum([r["binary"]["30"] for r in rows], axis=0).tolist(),
        "M1_confusion": np.sum([r["localization"] for r in rows], axis=0).tolist(),
    }


def intervals(rows: list[dict], unit: str, seed: int, replicates: int) -> dict:
    if unit not in ("tile", "event") or not rows or replicates <= 0:
        raise ValueError("invalid bootstrap sample")
    ids = sorted({r[unit] for r in rows})
    size = len(ids)
    sampled = np.random.Generator(np.random.PCG64(seed)).integers(size, size=(replicates, size))
    counts = np.zeros((replicates, size), dtype=np.int64)
    np.add.at(counts, (np.arange(replicates)[:, None], sampled), 1)
    values = _values(rows, counts[:, [ids.index(r[unit]) for r in rows]])
    result = {}
    for key, dist in values.items():
        finite = dist[np.isfinite(dist)]
        bounds = (
            np.quantile(finite, [0.025, 0.975], method="linear").tolist() if finite.size else [None, None]
        )
        result[key] = {"ci95": bounds, "defined": int(finite.size)}
    return result
