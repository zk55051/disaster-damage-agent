"""N15 offline flood detection. This CPU method is independent of DORA."""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import rasterio
from affine import Affine
from scipy import ndimage
from skimage.filters import threshold_otsu

from flood_figures import make_figures


ROOT = Path(__file__).resolve().parents[1]
AOI_HASH = "8cca1672d3c7f5f4d363bc15f3efc856f5cff25cf82413521e8e76b1278ce1a0"
HUARONG_HASH = "e7d6fe51c128ef2a363b447b3140eb4d7870ec37b75f4cec9e4a3e9554ff7b2a"
WORLDCOVER_CLASSES = [10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100]


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_layer(path, aoi):
    with rasterio.open(path) as ds:
        expected_transform = Affine.from_gdal(*aoi["gdal_geotransform"])
        if (ds.count != 1 or ds.crs != rasterio.crs.CRS.from_string(aoi["projected_crs"])
                or (ds.height, ds.width) != (aoi["grid_height_px"], aoi["grid_width_px"])
                or not ds.transform.almost_equals(expected_transform, precision=1e-5)):
            raise ValueError(f"Raster does not match the frozen AOI grid: {path.name}")
        return ds.read(1, masked=True).astype("float64").filled(np.nan)


def power_to_db(power):
    valid = np.isfinite(power) & (power > 0)
    kernel = np.ones((5, 5))
    total = ndimage.convolve(np.where(valid, power, 0), kernel, mode="constant", cval=0)
    count = ndimage.convolve(valid.astype(np.uint8), kernel.astype(np.uint8), mode="constant", cval=0)
    db = np.full_like(power, np.nan, dtype=np.float64)
    db[valid] = 10 * np.log10(total[valid] / count[valid])
    return db


def classify(pre, post, dem, cover, geometry_ok, pixel, center_rc):
    pre_db, post_db = power_to_db(pre), power_to_db(post)
    post_valid = np.isfinite(post_db)
    if not post_valid.any():
        raise ValueError("Post-event VV contains no positive valid power")
    th_raw = float(threshold_otsu(post_db[post_valid], nbins=256))
    th = th_raw if -24 <= th_raw <= -15 else -18.0
    gy, gx = np.gradient(dem, pixel, pixel)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    paired = np.isfinite(pre_db) & post_valid
    observed = paired & np.isfinite(dem) & np.isfinite(slope) & geometry_ok
    eligible = observed & (slope <= 5)
    wc_valid = np.isin(cover, WORLDCOVER_CLASSES)
    built = wc_valid & (cover == 50)
    candidate = eligible & (post_db <= th) & (pre_db > th) & ((pre_db - post_db) >= 3)
    labels, _ = ndimage.label(candidate, structure=np.ones((3, 3), dtype=bool))
    sizes = np.bincount(labels.ravel())
    keep = sizes >= 10
    keep[0] = False
    flood = keep[labels]
    suspect = eligible & built & ((post_db - pre_db) >= 3)
    row, col = np.ogrid[:pre.shape[0], :pre.shape[1]]
    center_disk = ((row + 0.5 - center_rc[0]) * pixel) ** 2 + ((col + 0.5 - center_rc[1]) * pixel) ** 2 <= 500 ** 2
    matching_labels = np.unique(labels[flood & center_disk])
    pixel_area = pixel * pixel
    def area(mask):
        return int(np.count_nonzero(mask)) * pixel_area
    stats = {
        "raw_otsu_db": th_raw, "water_threshold_db": th,
        "fallback_threshold_used": not (-24 <= th_raw <= -15),
        "aoi_area_m2": int(pre.size) * pixel_area,
        "paired_radar_valid_m2": area(paired),
        "primary_observed_m2": area(observed),
        "primary_eligible_m2": area(eligible),
        "slope_over_5_excluded_m2": area(observed & ~eligible),
        "worldcover_valid_on_eligible_m2": area(eligible & wc_valid),
        "flood_on_unknown_worldcover_m2": area(flood & ~wc_valid),
        "flood_area_m2": area(flood),
        "flooded_built_up_area_m2": area(flood & built),
        "suspected_unverified_built_up_brightening_m2": area(suspect),
        "removed_small_component_m2": area(candidate & ~flood),
        "retained_component_count": int(keep.sum()),
        "center_500m_component_count": int(matching_labels.size),
        "center_500m_flood_area_m2": area(flood & center_disk),
        "center_500m_observed_m2": area(observed & center_disk),
    }
    return stats, pre_db, post_db, flood, suspect, observed, built


def acquisitions_ok(receipt, aoi):
    stamps = []
    for key in ("pre", "post"):
        item = receipt[key]
        for field in ("id", "acquired_utc", "relative_orbit", "data_type", "radiometry", "native_spacing_m"):
            if item.get(field) is None or item[field] == "":
                raise ValueError(f"Missing acquisition provenance {key}.{field}")
        dt = datetime.fromisoformat(item["acquired_utc"].replace("Z", "+00:00"))
        if dt.utcoffset() != timedelta(0):
            raise ValueError(f"{key}.acquired_utc must include a UTC offset")
        stamps.append(dt.astimezone(timezone(timedelta(hours=8))).date())
    if not receipt.get("geometry_mask"):
        raise ValueError("Missing geometry mask provenance")
    before, after = stamps
    before_window = aoi.get("pre_window_local", ["2025-06-01", "2025-06-19"])
    after_window = aoi.get("post_window_local", ["2025-06-24", "2025-06-30"])
    return (receipt.get("selection_verified") is True
            and date.fromisoformat(before_window[0]) <= before <= date.fromisoformat(before_window[1])
            and date.fromisoformat(after_window[0]) <= after <= date.fromisoformat(after_window[1])
            and int(receipt["pre"]["relative_orbit"]) == int(receipt["post"]["relative_orbit"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", choices=("rongjiang_flood", "huarong_tuanzhou_breach"), required=True)
    parser.add_argument("--inputs", type=Path, default=Path("D:/dda/n15/work/C"))
    parser.add_argument("--out", type=Path, default=ROOT / "C")
    args = parser.parse_args()
    start, cpu_start = time.perf_counter(), time.process_time()
    fallback = args.scene == "huarong_tuanzhou_breach"
    aoi_path = ROOT / "C" / "aoi_huarong.json" if fallback else ROOT / "aoi.json"
    aoi_hash = HUARONG_HASH if fallback else AOI_HASH
    if file_hash(aoi_path) != aoi_hash:
        raise ValueError("AOI differs from the pre-search freeze")
    aoi = next(s for s in json.loads(aoi_path.read_text(encoding="utf-8"))["scenes"] if s["scene"] == args.scene)
    receipt_path = args.out / "acquisition.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    selection_ok = acquisitions_ok(receipt, aoi)
    if not selection_ok:
        raise ValueError("Scene selection is unverified or the pair violates the frozen temporal/orbit criteria")
    if (args.out / "numbers.json").exists() or (args.out / "manual_kit").exists():
        raise FileExistsError("Prior results or manual kit present. Preserve them and choose a fresh output directory.")
    layers = {}
    hashes = {}
    for key in ("pre_power", "post_power", "dem", "worldcover", "pre_invalid_geometry", "post_invalid_geometry"):
        path = args.inputs / f"{key}.tif"
        if key.endswith("invalid_geometry") and not path.exists():
            continue
        layers[key] = read_layer(path, aoi)
        hashes[path.name] = file_hash(path)
    geometry_ok = np.ones_like(layers["dem"], dtype=bool)
    for key in ("pre_invalid_geometry", "post_invalid_geometry"):
        if key in layers:
            # Only 0 is declared valid; includes nodata/NaN in the excluded region.
            geometry_ok &= layers[key] == 0
    pixel = aoi["pixel_size_m"]
    center = (aoi["grid_height_px"] / 2, aoi["grid_width_px"] / 2)
    stats, pre, post, flood, suspect, observed, built = classify(
        layers["pre_power"], layers["post_power"], layers["dem"], layers["worldcover"], geometry_ok, pixel, center)
    if not observed.any() or stats["worldcover_valid_on_eligible_m2"] == 0:
        raise ValueError("Insufficient valid shared observations to report flood and WorldCover overlay")
    analysis_s = time.perf_counter() - start
    mask_file = args.out / "flood_mask.tif"
    with rasterio.open(mask_file, "w", driver="GTiff", width=aoi["grid_width_px"], height=aoi["grid_height_px"],
                       count=1, dtype="uint8", nodata=255, crs=aoi["projected_crs"],
                       transform=Affine.from_gdal(*aoi["gdal_geotransform"]), compress="deflate") as ds:
        ds.write(np.where(observed, flood, 255).astype("uint8"), 1)
        ds.set_band_description(1, "0: non-flood or slope-excluded; 1: detected flood; 255: unobserved")
    stats.update({
        "scene": aoi["scene"], "aoi_sha256": aoi_hash,
        "acquisition_json_sha256": file_hash(receipt_path), "input_raster_sha256": hashes,
        "pre": receipt["pre"], "post": receipt["post"], "grid_spacing_m": pixel, "dem_native_spacing_m": 30,
        "worldcover_year": 2021, "geometry_mask_provenance": receipt["geometry_mask"],
        "geometry_mask_files": sorted(k for k in hashes if "invalid_geometry" in k),
        "selection_verified": selection_ok, "method": "Classical VV change detection, independent of DORA",
        "water_comparison": "VV dB <= threshold",
        "filter": "5x5 normalized mean of positive finite linear power in the AOI; clipped at AOI boundaries; missing center remains missing.",
        "otsu_population": "All valid post-event filtered VV dB in AOI, prior to slope and separate geometry masks.",
        "slope": "np.gradient, centered differences and one-sided AOI edge, degrees; elevation and both derivatives must be finite.",
        "connected_neighbours": 8, "min_component_px": 10,
        "suspected_metric": "Valid terrain, both radar dates, WorldCover 50, and post minus pre >=3 dB; reported separately without component filtering.",
        "center_radius_rule": "Any retained component containing a pixel center within 500 m of the frozen point (Euclidean UTM grid).",
        "center_definition": aoi["center_definition"],
        "source_center_max_rounding_m_if_nearest_hundredth": aoi.get("maximum_coordinate_rounding_m_if_nearest_hundredth"),
        "compute_device": "CPU", "gpu_used": False, "gpu_peak_memory_bytes": None,
        "detection_with_input_checks_wall_s": analysis_s, "flood_mask_sha256": file_hash(mask_file),
    })
    make_figures(args.out, pre, post, flood, built, observed, aoi, stats, receipt)
    stats["triptych_sha256"] = file_hash(args.out / "triptych.png")
    stats["video_eligible"] = selection_ok and stats["flood_area_m2"] > 0 and stats["center_500m_component_count"] > 0
    stats["total_cpu_s"] = time.process_time() - cpu_start
    stats["total_wall_s"] = time.perf_counter() - start
    (args.out / "numbers.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                            encoding="utf-8", newline="\n")
    print(json.dumps({k: stats[k] for k in ("video_eligible", "flood_area_m2", "center_500m_component_count", "total_wall_s")}))


if __name__ == "__main__":
    main()
