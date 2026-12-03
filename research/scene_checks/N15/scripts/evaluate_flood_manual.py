"""Evaluate a returned blind markup after the team has finished drawing."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from affine import Affine
import numpy as np
from PIL import Image
import rasterio


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def utc_stamp(stamp):
    parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Time must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def evaluate(results, marked, timing):
    kit = results / "manual_kit"
    frame = json.loads((kit / "frame.json").read_text(encoding="utf-8"))
    numbers = json.loads((results / "numbers.json").read_text(encoding="utf-8"))
    if frame["aoi_sha256"] != numbers["aoi_sha256"]:
        raise ValueError("Manual kit AOI differs from the flood mask evidence")
    if file_hash(kit / "post.png") != frame["blind_png_sha256"]["post"] or file_hash(kit / "pre.png") != frame["blind_png_sha256"]["pre"]:
        raise ValueError("The original blind radar PNG changed")
    mask_file = results / "flood_mask.tif"
    if file_hash(mask_file) != numbers["flood_mask_sha256"]:
        raise ValueError("Prediction mask changed after evidence assembly")
    with Image.open(kit / "post.png") as reference, Image.open(marked) as returned:
        if returned.format != "PNG" or returned.size != reference.size:
            raise ValueError("Return an unscaled PNG cropped to the original full canvas")
        original = np.asarray(reference.convert("RGB"))
        rgba = np.asarray(returned.convert("RGBA"))
        if (rgba[..., 3] != 255).any():
            raise ValueError("Transparent pixels are not supported")
        submitted = rgba[..., :3]
    red = np.all(submitted == [255, 0, 0], axis=2)
    if (np.any(submitted != original, axis=2) & ~red).any():
        raise ValueError("Pixels changed to colors other than pure red; check for antialiasing or a transformed canvas")
    left, top = frame["frame_left_top_px"]
    w, h = frame["frame_width_height_px"]
    annotation = red[top:top+h, left:left+w]
    if annotation.sum() != red.sum():
        raise ValueError("Pure red pixels outside the AOI")
    with rasterio.open(mask_file) as prediction:
        if ((prediction.width, prediction.height) != (w, h) or prediction.nodata != 255
                or prediction.crs != rasterio.crs.CRS.from_string(frame["projected_crs"])
                or not prediction.transform.almost_equals(Affine.from_gdal(*frame["gdal_geotransform"]), precision=1e-5)):
            raise ValueError("Mask and blind drawing do not share the same grid")
        classified = prediction.read(1)
        if not np.isin(classified, [0, 1, 255]).all():
            raise ValueError("Unknown class in the prediction mask")
        area = abs(prediction.transform.a * prediction.transform.e)
    valid = classified != 255
    manual = annotation & valid
    model = classified == 1
    union = int(np.count_nonzero(model | manual))
    intersection = int(np.count_nonzero(model & manual))
    human_n = int(manual.sum())
    time_record = json.loads(timing.read_text(encoding="utf-8"))
    start, end = (utc_stamp(time_record[k]) for k in ("start", "end"))
    if end < start:
        raise ValueError("End precedes start")
    return {
        "scene": numbers["scene"], "aoi_sha256": frame["aoi_sha256"],
        "pre_acquired_utc": numbers["pre"]["acquired_utc"], "post_acquired_utc": numbers["post"]["acquired_utc"],
        "grid_spacing_m": frame["pixel_size_m"], "flood_mask_sha256": numbers["flood_mask_sha256"],
        "blank_post_png_sha256": frame["blind_png_sha256"]["post"], "marked_png_sha256": file_hash(marked),
        "timing_json_sha256": file_hash(timing), "pixel_area_m2": area,
        "common_valid_area_m2": int(valid.sum()) * area,
        "algorithm_area_m2": int(model.sum()) * area, "manual_area_on_valid_pixels_m2": human_n * area,
        "manual_excluded_nodata_m2": int((annotation & ~valid).sum()) * area,
        "intersection_m2": intersection * area, "union_m2": union * area,
        "iou": intersection / union if union else None,
        "algorithm_to_manual_area_ratio": int(model.sum()) / human_n if human_n else None,
        "started_utc": start.isoformat(), "finished_utc": end.isoformat(),
        "manual_elapsed_sec": (end - start).total_seconds(),
        "included_in_video_decision": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene-dir", type=Path, default=Path(__file__).resolve().parents[1] / "C")
    parser.add_argument("--marked", type=Path, required=True)
    parser.add_argument("--timing", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    metrics = evaluate(args.scene_dir, args.marked, args.timing)
    with args.out.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(metrics, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")
