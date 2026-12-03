"""Offline N17 error-recovery analysis on N09's locked development cohort."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml
from PIL import Image
from scipy.stats import rankdata

from ddagent.data.io import contained_path
from ddagent.eval.xbd_accuracy import Building, _footprint_window, read_buildings, score_tile
from ddagent.hashing import sha256_file_uncached as sha


class ReproductionError(ValueError):
    """A frozen reference failed a check. No ranked output can be published."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReproductionError(message)


def _read(path: Path, digest: str | None = None) -> dict | list:
    if digest is not None:
        _require(sha(path) == digest, f"reference SHA mismatch: {path.name}")
    return json.loads(path.read_bytes())


def _by_tile(records: list[dict]) -> dict[str, dict]:
    indexed = {r["tile"]: r for r in records}
    _require(len(indexed) == len(records), "duplicate tile")
    return indexed


@dataclass(frozen=True)
class ScoringTile:
    tile: str
    event: str
    mask_path: Path
    mask_sha256: str
    label_sha256: str
    buildings: list[Building]
    matrix: list[list[int]]


def reproduce_n09(repo: Path, n09: Path) -> tuple[list[ScoringTile], dict]:
    """Verify frozen inputs and repeat N09 M2 before examining any probabilities."""
    receipt = _read(n09 / "C/score_receipt.json")
    lock = _read(repo / "configs/n09_seg_accuracy_plan.lock.json", receipt["plan_sha256"])
    summary = _read(repo / "src/ddagent/product/assets/xbd_seg_accuracy.json", receipt["summary_sha256"])
    _require(summary["plan_sha256"] == receipt["plan_sha256"], "summary plan identity")
    whitelist = _by_tile(_read(n09 / "A/main_whitelist.json", lock["main_whitelist_sha256"])["tiles"])
    files = _read(n09 / "B/extraction.json", lock["files_manifest_sha256"])
    paths = n09 / "B/paths.yaml"
    _require(sha(paths) == files["root_config_sha256"], "label root identity")
    label_root = Path(yaml.safe_load(paths.read_bytes())["xbd_dev_root"]) / "members"
    frozen = _read(n09 / "C/per_tile.json", receipt["per_tile_sha256"])
    _require(frozen["plan_sha256"] == receipt["plan_sha256"], "per-tile plan identity")
    historical = _by_tile(frozen["tiles"])
    inference = _read(n09 / "C/native01/inference.json", frozen["inference_sha256"])
    main = _by_tile([r for r in inference if r["main"] is True])
    _require(main.keys() == historical.keys() == whitelist.keys(), "N09 cohort membership")
    _require(len(main) == lock["counts"]["planned"] == 17, "N09 tile count")
    dev = set(_read(repo / "configs/event_split.json")["dev_events"])
    tiles, checks = [], []
    total = np.zeros((2, 2), dtype=np.int64)
    for tile, entry in sorted(whitelist.items()):
        reference, native = historical[tile], main[tile]
        event = entry["event"]
        _require(event in dev and event == native["event"] == reference["event"], "development event")
        member = entry["members"]["post_label"]
        label_path = contained_path(label_root, member)
        label_sha = files["files"][member]["sha256"]
        _require(sha(label_path) == label_sha == reference["label_sha256"], "label identity")
        for mode in ("cold", "hot"):
            native_mask = Path(native[mode]["mask"]).resolve(strict=True)
            _require(native_mask.is_relative_to((n09 / "C/native01/runtime").resolve()), "mask root")
            _require(sha(native_mask) == native[mode]["mask_sha256"] == reference["mask_sha256"], "N09 mask SHA")
        mask_path = Path(native["cold"]["mask"])
        buildings, metadata = read_buildings(label_path)
        with Image.open(mask_path) as image:
            _require(image.size == (metadata["width"], metadata["height"]), "label and mask dimensions")
            mask = np.asarray(image)
        result = score_tile(mask, buildings, native["gsd"], None)
        matrix = result["binary"]["30"]
        _require(matrix == reference["binary"]["30"], f"N09 confusion mismatch: {tile}")
        _require(result["eligible"] == reference["eligible"], "N09 eligible buildings mismatch")
        total += matrix
        tiles.append(ScoringTile(tile, event, mask_path, reference["mask_sha256"], label_sha, buildings, matrix))
        checks.append({"tile": tile, "event": event, "cold_hot_mask_sha256": reference["mask_sha256"],
                       "label_sha256": label_sha, "eligible": result["eligible"], "M2_confusion": matrix})
    _require(total.tolist() == summary["M2_confusion"], "pooled N09 confusion")
    _require(int(total.sum()) == 762 and (total[1, 0], total[0, 1]) == (34, 6), "N17 error-count gate")
    return tiles, {
        "historical_mask_and_M2_gate": True, "plan_sha256": receipt["plan_sha256"],
        "summary_sha256": receipt["summary_sha256"], "per_tile_sha256": receipt["per_tile_sha256"],
        "main_whitelist_sha256": lock["main_whitelist_sha256"], "inference_sha256": frozen["inference_sha256"],
        "eligible": int(total.sum()), "false_negatives": int(total[1, 0]), "false_positives": int(total[0, 1]),
        "M2_confusion": total.tolist(), "tiles": checks,
    }


def building_rows(mask: np.ndarray, confidence: np.ndarray, buildings: list[Building]) -> Iterator[dict]:
    """Evaluate at pixel centers, preserving holes, overlaps and annotation order."""
    _require(mask.ndim == 2 and mask.dtype.kind in "iu" and np.isin(mask, [0, 1, 2, 3]).all(), "invalid mask")
    _require(confidence.shape == mask.shape and confidence.dtype.kind == "f", "confidence grid")
    _require(np.logical_and(confidence >= 0, confidence <= 1).all(), "invalid confidence")
    for ordinal, building in enumerate(buildings, start=1):
        if building.severity == 0:
            continue
        window = _footprint_window(building.footprint, *mask.shape)
        if window is None or not window[1].any():
            continue
        slices, pixels = window
        votes = np.bincount(mask[slices][pixels], minlength=4)
        area = int(votes.sum())
        # Compare damaged-class maximum to intact; a tie goes to higher severity.
        detected = 100 * int(votes[1:].sum()) >= 30 * area
        predicted = bool(detected and votes[2:].max() >= votes[1])
        actual = building.severity >= 2
        yield {"building_ordinal": ordinal, "footprint_pixels": area,
               "confidence": float(confidence[slices][pixels].mean(dtype=np.float64)),
               "is_error": actual != predicted, "error_kind": ("FN" if actual else "FP") if actual != predicted else None,
               "actual_damaged": actual, "predicted_damaged": predicted}


def ranked_metrics(rows: list[dict]) -> tuple[list[dict], dict]:
    """Break exact ties with tile and stable source ordinal. AUROC gives ties half credit."""
    if not rows:
        raise ValueError("empty review cohort")
    ranked = [dict(r) for r in rows]
    for key, field in (("confidence", "confidence_rank"), ("footprint_pixels", "area_rank")):
        ranked.sort(key=lambda r, k=key: (r[k], r["tile"], r["building_ordinal"]))
        for position, row in enumerate(ranked, 1):
            row[field] = position
    ranked.sort(key=lambda r: r["confidence_rank"])
    errors = np.array([r["is_error"] for r in ranked], dtype=bool)
    n_wrong, n_right = int(errors.sum()), int((~errors).sum())
    auc = None
    if n_wrong and n_right:
        ranks = rankdata([1.0 - r["confidence"] for r in ranked], method="average")
        auc = float((ranks[errors].sum() - n_wrong * (n_wrong + 1) / 2) / (n_wrong * n_right))
    budgets = {}
    for percent in (10, 20):
        count = (percent * len(ranked) + 99) // 100
        by_conf = sum(r["is_error"] for r in ranked[:count])
        by_area = sum(r["is_error"] for r in ranked if r["area_rank"] <= count)
        budgets[str(percent)] = {
            "reviewed": count, "confidence_errors": by_conf, "area_errors": by_area,
            "confidence_coverage": by_conf / n_wrong if n_wrong else None,
            "area_coverage": by_area / n_wrong if n_wrong else None,
            "random_expected_coverage": percent / 100, "random_expected_errors": n_wrong * percent / 100,
        }
    return ranked, {"eligible": len(rows), "errors": n_wrong, "auroc": auc, "budgets": budgets}


def evaluate_priority(repo: Path, n09: Path, probability_gate: Path) -> tuple[list[dict], dict]:
    """Open score arrays only after validating both complete cohort-wide gates."""
    tiles, reproduction = reproduce_n09(repo, n09)
    gate = _read(probability_gate)
    _require(gate["complete"] is True, "incomplete probability-mask verification")
    verified = _by_tile(gate["tiles"])
    _require(verified.keys() == {t.tile for t in tiles}, "probability cohort mismatch")
    arrays = {}
    for tile in tiles:
        proof = verified[tile.tile]
        _require(proof["main"] is True and proof["mask_sha256"] == tile.mask_sha256, "probability mask SHA")
        differences = proof["argmax_mismatch_pixels"]
        _require(type(differences) is int and differences == 0, "probability argmax mismatch")
        path = contained_path(probability_gate.parent, proof["confidence_file"])
        _require(sha(path) == proof["confidence_sha256"], "confidence file SHA")
        arrays[tile.tile] = path

    rows = []
    for tile in tiles:
        with Image.open(tile.mask_path) as image:
            mask = np.asarray(image)
        confidence = np.load(arrays[tile.tile], allow_pickle=False)
        detail = list(building_rows(mask, confidence, tile.buildings))
        matrix = np.zeros((2, 2), dtype=np.int64)
        for row in detail:
            matrix[int(row["actual_damaged"]), int(row["predicted_damaged"])] += 1
            rows.append({"tile": tile.tile, "event": tile.event, **row})
        _require(matrix.tolist() == tile.matrix, "per-building reproduction mismatch")
    ranked, overall = ranked_metrics(rows)
    events = {}
    for event in sorted({r["event"] for r in rows}):
        _, events[event] = ranked_metrics([r for r in rows if r["event"] == event])
    budget = overall["budgets"]["20"]
    passes = budget["confidence_coverage"] > max(budget["area_coverage"], budget["random_expected_coverage"])
    return ranked, {
        "schema": "n17-review-priority-v1", "tiles": len(tiles), "overall": overall,
        "by_event": events, "material_claim_supported": passes,
        "probability_gate_sha256": sha(probability_gate), "n09_summary_sha256": reproduction["summary_sha256"],
        "n09_plan_sha256": reproduction["plan_sha256"],
        "ties": "ascending tile ID, then one-based ordinal among source building features",
        "area": "number of pixel centers inside the footprint on the N09 grid",
    }
