"""Read N17 probability caches to prioritize detected regions and possible omissions."""

import math

import numpy as np
from scipy.ndimage import find_objects, label

from ddagent.product import confidence
from ddagent.product.cases import RegisteredCase
from ddagent.product.review import Inventory, footprint_centroid

# Engineering minimum footprint, in physical units on the *working* grid.
MIN_ROOF_AREA_M2 = 9.0


def _missed_candidates(
    residual: np.ndarray, native_mask: np.ndarray, valid_mask: np.ndarray | None, gsd: float,
) -> tuple[int, list[dict]]:
    eligible = (native_mask == 0) & (residual >= .30) & (residual < .50)
    if valid_mask is not None:
        if valid_mask.shape != native_mask.shape or valid_mask.dtype != np.bool_:
            raise ValueError("有效域与推理网格不匹配")
        eligible &= valid_mask
    # Four-neighbour connectivity keeps roofs touching at a single corner separate.
    labels, n_labels = label(eligible)
    if n_labels == 0:
        return 0, []
    areas = np.bincount(labels.ravel(), minlength=n_labels + 1)
    pixel_area = gsd**2
    ids = np.flatnonzero(areas[1:] >= math.ceil(MIN_ROOF_AREA_M2 / pixel_area)) + 1
    if ids.size == 0:
        return 0, []
    totals = np.bincount(labels.ravel(), weights=residual.ravel(), minlength=n_labels + 1)
    means = totals[ids] / areas[ids]
    order = np.lexsort((ids, -areas[ids], -means))[:5]
    best = ids[order]
    ranks = np.zeros(n_labels + 1, dtype=np.uint8)
    ranks[best] = np.arange(1, len(best) + 1)
    windows = find_objects(ranks[labels], max_label=len(best))
    candidates = []
    for rank, (component, window) in enumerate(zip(best, windows, strict=True), start=1):
        y, x = window
        pixels = int(areas[component])
        candidates.append({
            "key": f"missed-{rank}",
            "rank": rank,
            "bbox": [x.start, y.start, x.stop, y.stop],
            "centroid_px": footprint_centroid(labels, int(component), window),
            "pixels": pixels,
            "area_m2": pixels * pixel_area,
            "mean_residual": float(totals[component] / pixels),
        })
    return int(ids.size), candidates


def load_review_confidence(case: RegisteredCase, inventory: Inventory) -> dict | None:
    """Verify one probability cube against the native mask, then compute both review queues."""
    from ddagent.product.preprocess import read_valid_mask

    if case.case_id != inventory.sources["case_id"]:
        raise ValueError("区域与登记案例身份不一致")
    if not confidence._cache(case).exists():
        return None
    existing = confidence._load(case, confidence.confidence_identity(case))
    if existing is None:
        return None
    receipt, probabilities = existing
    levels = np.zeros(len(inventory.regions) + 1, dtype=np.uint8)
    for region in inventory.regions.values():
        levels[region["serial"]] = region["level"]
    native_mask = levels[inventory.grid]
    confidence.require_matching_mask(probabilities, native_mask)
    # Inventory.build already verified this partition against the actual signed mask.
    sums = np.bincount(inventory.grid.ravel(), weights=probabilities.max(axis=0).ravel(),
                       minlength=len(levels))
    scores = {key: float(sums[r["serial"]] / r["pixels"]) for key, r in inventory.regions.items()}
    valid_mask = read_valid_mask(case)
    count, candidates = _missed_candidates(1 - probabilities[0], native_mask, valid_mask, inventory.gsd)
    return {
        "scores": scores, "missed_candidates": candidates, "missed_candidate_count": count,
        "min_roof_area_m2": MIN_ROOF_AREA_M2, "probabilities_sha256": receipt["probabilities_sha256"],
        "mask_sha256": inventory.sources["mask_sha256"], "probability_identity": receipt["identity"],
        "preprocess_sha256": getattr(case, "preprocess_sha256", None),
    }
