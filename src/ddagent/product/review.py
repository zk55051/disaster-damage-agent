"""Human decisions on immutable vector features of one product report."""

import hashlib
import io
import json
import math
import os
import re
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from affine import Affine
from PIL import Image, ImageDraw
from rasterio.features import rasterize
from rasterio.io import MemoryFile
from scipy.ndimage import binary_erosion, find_objects

from ddagent.data.io import json_bytes
from ddagent.hashing import sha256_bytes
from ddagent.ledger import store as disk

DECISIONS = {"confirm": "确认", "1": "改为完好", "2": "改为部分损毁", "3": "改为全毁", "unknown": "无法判断"}
LEVEL_NAMES = ("背景", "完好", "部分损毁", "全毁")


class Conflict(ValueError):
    """Displayed report or journal revision is stale."""


def footprint_centroid(grid: np.ndarray, serial: int, window: tuple[slice, slice]) -> list[float]:
    """Mean column and row of footprint pixels, using zero-based pixel-center indices."""
    y, x = window
    footprint = grid[window] == serial
    col_weights = footprint.sum(axis=0)
    row_weights = footprint.sum(axis=1)
    return [float(np.average(np.arange(x.start, x.stop), weights=col_weights)),
            float(np.average(np.arange(y.start, y.stop), weights=row_weights))]


@dataclass
class Inventory:
    sources: dict
    gsd: float
    regions: dict
    grid: np.ndarray

    def ordered(self, scope: str, scores: dict[str, float] | None) -> list[dict]:
        regions = (r for r in self.regions.values() if scope == "all" or r["level"] in (2, 3))
        return sorted(regions, key=lambda r: (
            scores[r["key"]] if scores is not None else 0, -r["pixels"], r["serial"]
        ))

    @classmethod
    def build(cls, report: dict, session: str, ledger_sha: str, receipt_sha: str, read_file):
        if not report["complete"]:
            raise ValueError("incomplete measurements")
        stats = report["measurements"]
        mask_stat = stats["total_damaged_area_m2"]
        mask_item = report["files"][mask_stat["file"]]
        mask_bytes = read_file(mask_item["download"])
        if sha256_bytes(mask_bytes) != mask_stat["sha256"]:
            raise ValueError("mask identity changed")
        with Image.open(io.BytesIO(mask_bytes)) as image:
            mask = np.asarray(image)
            geotiff = image.format == "TIFF"
        transform = Affine.identity()
        if geotiff:
            with MemoryFile(mask_bytes) as memory, memory.open(driver="GTiff") as dataset:
                if dataset.crs is not None:
                    transform = dataset.transform
        if mask.ndim != 2 or not np.isin(mask, (0, 1, 2, 3)).all():
            raise ValueError("invalid mask")
        sources = {
            "case_id": report["case_id"],
            "session_sha256": sha256_bytes(session.encode()),
            "ledger_sha256": ledger_sha,
            "receipt_sha256": receipt_sha,
            "mask_sha256": mask_stat["sha256"],
            "vector_sha256": {},
        }
        grid = np.zeros(mask.shape, dtype=np.int32)
        regions, shapes = {}, []
        gsd = report["gsd_m"]
        for level in (1, 2, 3):
            stat = stats[f"level_{level}_count"]
            vector = read_file(report["files"][stat["file"]]["download"])
            if sha256_bytes(vector) != stat["sha256"]:
                raise ValueError("vector identity changed")
            sources["vector_sha256"][str(level)] = stat["sha256"]
            features = json.loads(vector)["features"]
            if len(features) != stat["value"]:
                raise ValueError("vector count mismatch")
            for index, feature in enumerate(features):
                props = feature["properties"]
                if props["class"] != level:
                    raise ValueError("invalid feature")
                serial = len(regions) + 1
                key = f"{level}-{index}"
                regions[key] = {
                    "key": key,
                    "level": level,
                    "index": index,
                    "serial": serial,
                    "model_pixel_count": props.get("pixel_count"),
                }
                shapes.append((feature["geometry"], serial))
        if shapes:
            rasterize(shapes, out=grid, transform=transform, all_touched=False, skip_invalid=False)
        level_by_serial = np.array([0, *(r["level"] for r in regions.values())], dtype=np.uint8)
        if not np.array_equal(level_by_serial[grid], mask):
            raise ValueError("vectors do not partition original mask")
        counts = np.bincount(grid.ravel(), minlength=len(regions) + 1)
        for region, window in zip(regions.values(), find_objects(grid), strict=True):
            pixels = int(counts[region["serial"]])
            if window is None or (transform == Affine.identity() and region["model_pixel_count"] != pixels):
                raise ValueError("feature footprint differs from pixel receipt")
            region.update(pixels=pixels, area=pixels * gsd**2)
            y, x = window
            region["bbox"] = (x.start, y.start, x.stop, y.stop)
            region["centroid_px"] = footprint_centroid(grid, region["serial"], window)
        for level in (1, 2, 3):
            if not math.isclose(
                np.count_nonzero(mask == level) * gsd**2,
                stats[f"level_{level}_area_m2"]["value"],
                abs_tol=0.005,
            ):
                raise ValueError("area receipt mismatch")
        return cls(sources, gsd, regions, grid)

    def crop(self, key: str, image_path: Path) -> str:
        return self.preview(self.regions[key], image_path)

    def preview(self, region: dict, image_path: Path) -> str:
        """Crop either an original feature footprint or a separate candidate box."""
        import base64

        x0, y0, x1, y1 = region["bbox"]
        height, width = self.grid.shape
        margin = max(16, round(max(x1 - x0, y1 - y0) * 0.22))
        bounds = (max(0, x0 - margin), max(0, y0 - margin), min(width, x1 + margin), min(height, y1 + margin))
        left, top, right, bottom = bounds
        with Image.open(image_path) as raw:
            if raw.size != (width, height):
                raise ValueError("input grid mismatch")
            crop = raw.crop(bounds).convert("RGB")
        if "serial" in region:
            selected = self.grid[top:bottom, left:right] == region["serial"]
            outline = selected & ~binary_erosion(selected)
            pixels = np.asarray(crop).copy()
            pixels[outline] = (255, 218, 68)
            crop = Image.fromarray(pixels)
        else:
            ImageDraw.Draw(crop).rectangle((x0-left, y0-top, x1-left-1, y1-top-1), outline=(255, 218, 68))
        crop.thumbnail((540, 540))
        out = io.BytesIO()
        crop.save(out, format="PNG")
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")

    def minimap(self, region: dict, image_path: Path) -> str:
        """Place the centroid crosshair and extent on the full post-event image."""
        import base64

        height, width = self.grid.shape
        with Image.open(image_path) as raw:
            if raw.size != (width, height):
                raise ValueError("input grid mismatch")
            overview = raw.convert("RGB")
        overview.thumbnail((440, 330), Image.Resampling.LANCZOS)
        # Upscale very small images so the pointer remains readable at this fixed display size.
        if max(overview.size) < 220:
            scale = 220 / max(overview.size)
            overview = overview.resize(tuple(max(1, round(n * scale)) for n in overview.size), Image.Resampling.NEAREST)
        sx, sy = overview.width / width, overview.height / height
        cx, cy = region["centroid_px"]
        px, py = round((cx + .5) * sx - .5), round((cy + .5) * sy - .5)
        x0, y0, x1, y1 = region["bbox"]
        left, top = math.floor(x0 * sx), math.floor(y0 * sy)
        right, bottom = math.ceil(x1 * sx) - 1, math.ceil(y1 * sy) - 1
        draw = ImageDraw.Draw(overview)
        for stroke, color in ((5, "#183332"), (2, "#feef84")):
            draw.line((max(0, px-13), py, min(overview.width-1, px+13), py), fill=color, width=stroke)
            draw.line((px, max(0, py-13), px, min(overview.height-1, py+13)), fill=color, width=stroke)
        draw.rectangle((left, top, right, bottom), outline="#ffb32e", width=2)
        out = io.BytesIO()
        overview.save(out, format="JPEG", quality=86)
        return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def _text(value: str, limit: int) -> str:
    if (
        not isinstance(value, str)
        or len(value) > limit
        or any(unicodedata.category(c).startswith("C") for c in value)
    ):
        raise ValueError("invalid review text")
    return value.strip()


def decision_fields(item: dict, inventory: Inventory) -> dict:
    if set(item) != {"request_id", "region", "decision", "reviewer", "note", "version", "source"}:
        raise ValueError("invalid form")
    if not all(isinstance(value, str) for value in item.values()):
        raise ValueError("invalid field type")
    if not re.fullmatch("[a-f0-9]{32}", item["request_id"]) or item["region"] not in inventory.regions:
        raise ValueError("unknown request or original region")
    if item["decision"] not in DECISIONS or not re.fullmatch("[a-f0-9]{64}", item["version"]):
        raise ValueError("invalid decision or revision")
    if item["source"] != sha256_bytes(json_bytes(inventory.sources)):
        raise Conflict("report changed")
    return {**item, "reviewer": _text(item["reviewer"], 60), "note": _text(item["note"], 500)}


@contextmanager
def _journal_lock(folder: Path):
    """Serialize other local server processes as well as concurrent HTTP tasks."""
    path = disk.child(folder, "review.lock")
    if path.exists() and path.stat().st_nlink != 1:
        raise ValueError("linked lock")
    with path.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as exc:
            raise Conflict("review journal busy") from exc
        yield
        # Closing the descriptor releases the OS lock, including after exceptions.


def _journal(folder: Path, inventory: Inventory):
    path = disk.child(folder, "reviews.jsonl")
    if path.exists() and path.stat().st_nlink != 1:
        raise ValueError("linked journal")
    raw = path.read_bytes() if path.exists() else b""
    latest, requests = {}, {}
    prefix = hashlib.sha256()
    for index, line in enumerate(raw.splitlines(keepends=True), start=1):
        row = json.loads(line)
        fields = decision_fields(row["input"], inventory)
        region = inventory.regions[fields["region"]]
        if (
            not line.endswith(b"\n")
            or row["revision"] != index
            or row["sources"] != inventory.sources
            or row["original_level"] != region["level"]
            or row["feature_index"] != region["index"]
            or fields["version"] != prefix.hexdigest()
            or fields["request_id"] in requests
        ):
            raise ValueError("review history inconsistent")
        latest[fields["region"]] = fields
        requests[fields["request_id"]] = fields
        prefix.update(line)
    return prefix.hexdigest(), latest, requests


def append_review(folder: Path, inventory: Inventory, item: dict) -> bool:
    fields = decision_fields(item, inventory)
    with _journal_lock(folder):
        version, _, requests = _journal(folder, inventory)
        existing = requests.get(fields["request_id"])
        if existing == fields:
            return False
        if existing or fields["version"] != version:
            raise Conflict("reload current revision")
        region = inventory.regions[fields["region"]]
        disk.append_jsonl(
            disk.child(folder, "reviews.jsonl"),
            {
                "input": fields,
                "sources": inventory.sources,
                "revision": len(requests) + 1,
                "original_level": region["level"],
                "feature_index": region["index"],
                "at": datetime.now(UTC).isoformat(),
            },
        )
    return True


def snapshot(folder: Path, inventory: Inventory) -> tuple[dict, str, dict]:
    with _journal_lock(folder):
        version, latest, requests = _journal(folder, inventory)
    levels = {str(i): {"regions": 0, "pixels": 0, "area_m2": 0.0} for i in (1, 2, 3)}
    coverage = {
        name: {"count": 0, "pixels": 0}
        for name in ("all", "graded", "unknown", "unseen", "damaged", "graded_damaged")
    }
    for key, region in inventory.regions.items():
        outcome = latest.get(key, {}).get("decision")
        level, pixels = region["level"], region["pixels"]
        graded = outcome not in (None, "unknown")
        chosen = int(outcome) if outcome in ("1", "2", "3") else level
        counts = levels[str(chosen)]
        counts["regions"] += 1
        counts["pixels"] += pixels
        buckets = ["all", "graded" if graded else "unknown" if outcome else "unseen"]
        if level >= 2:
            buckets.append("damaged")
            if graded:
                buckets.append("graded_damaged")
        for name in buckets:
            coverage[name]["count"] += 1
            coverage[name]["pixels"] += pixels
    for row in (*levels.values(), *coverage.values()):
        row["area_m2"] = row["pixels"] * inventory.gsd**2
    status = "未复核" if not latest else "全部复核" if coverage["all"] == coverage["graded"] else "部分复核"
    last = next(reversed(requests.values()), None) if requests else None
    data = {
        "schema": "regional-review-v1",
        "sources": inventory.sources,
        "log_sha256": version,
        "revision": len(requests),
        "status": status,
        "levels": levels,
        "coverage": coverage,
        "latest_review": ({k: last[k] for k in ("region", "decision", "reviewer", "note")} if last else None),
        "total_damaged_area_m2": levels["2"]["area_m2"] + levels["3"]["area_m2"],
    }
    payload = json_bytes(data)
    digest = sha256_bytes(payload)
    path = disk.child(folder, f"summary-{digest}.json")
    if not path.exists():
        disk.write_bytes(path, payload)
    elif path.read_bytes() != payload:
        raise ValueError("snapshot changed")
    return data, digest, latest
