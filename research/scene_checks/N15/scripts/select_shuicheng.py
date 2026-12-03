"""Select Shuicheng acquisitions by product-native cloud masks, then fetch twelve L1C bands."""
import argparse
import base64
import calendar
import hashlib
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree as ET

import numpy as np
import rasterio
import requests
from rasterio.warp import reproject, Resampling
from shapely.geometry import Polygon, box
from shapely.ops import unary_union


PREP = Path(__file__).resolve().parents[1]
RAW = Path("D:/dda/n15/raw/shuicheng")
OUT = PREP / "B"
HASH = "8cca1672d3c7f5f4d363bc15f3efc856f5cff25cf82413521e8e76b1278ce1a0"
BUCKET = "gcp-public-data-sentinel-2"
INDEX = f"https://storage.googleapis.com/storage/v1/b/{BUCKET}/o"
ASSETS = f"https://storage.googleapis.com/{BUCKET}/"
MGRS = "tiles/48/R/VQ/"
PRIVATE_FILE = OUT / "input_manifest_s2.json"
PRODUCT_LIMIT_BYTES = 3_000_000_000
LOCK = threading.Lock()


def utc():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Source:
    def __init__(self):
        self.records = json.loads(PRIVATE_FILE.read_text(encoding="utf-8")) if PRIVATE_FILE.exists() else {}

    def get(self, url, path, product, date, expected=None, md5=None):
        key = str(path)
        old = self.records.get(key)
        if old and path.is_file() and path.stat().st_size == old["bytes"] and sha(path) == old["sha256"]:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".part")
        with requests.get(url, stream=True, timeout=(15, 120)) as response:
            response.raise_for_status()
            with temp.open("wb") as f:
                digest = hashlib.sha256()
                md5sum = hashlib.md5()
                for block in response.iter_content(chunk_size=1_048_576):
                    f.write(block)
                    digest.update(block)
                    md5sum.update(block)
        n = temp.stat().st_size
        if expected is not None and n != int(expected):
            raise ValueError(f"size mismatch {path.name}: {n} != {expected}")
        if md5 and base64.b64encode(md5sum.digest()).decode() != md5:
            raise ValueError("GCS MD5 mismatch " + path.name)
        os.replace(temp, path)
        with LOCK:
            self.records[key] = dict(source_url=url, product_id=product, acquisition_utc=date,
                                     downloaded_utc=utc(), bytes=n, sha256=digest.hexdigest(), path=key)
            dump(PRIVATE_FILE, self.records)
        return path

    def listing(self, prefix, delimiter=None, product=None, date=None):
        params = {"prefix": prefix, "fields": "prefixes,nextPageToken,items(name,size,md5Hash)", "maxResults": 1000}
        if delimiter:
            params["delimiter"] = delimiter
        values = []
        while True:
            url = requests.Request("GET", INDEX, params=params).prepare().url
            key = hashlib.sha256(url.encode()).hexdigest()[:22]
            path = self.get(url, RAW / "catalog" / (key + ".json"), product or "GCS metadata: " + prefix, date)
            payload = json.loads(path.read_bytes())
            values.extend(payload.get("prefixes" if delimiter else "items", []))
            if not payload.get("nextPageToken"):
                break
            params["pageToken"] = payload["nextPageToken"]
        return values

    def asset(self, item, product, date):
        filename = item["name"].rsplit("/", 1)[1]
        return self.get(ASSETS + quote(item["name"]), RAW / product / filename, product, date,
                        item["size"], item.get("md5Hash"))


def find_asset(items, pattern):
    found = [item for item in items if re.search(pattern, item["name"])]
    if len(found) != 1:
        raise ValueError(f"Expected 1 match for {pattern}, found {len(found)}")
    return found[0]


def ring(node):
    pos = node.find(".//{*}posList")
    values = np.fromstring(pos.text, sep=" ")
    dim = int(pos.attrib.get("srsDimension", "2"))
    return values.reshape(-1, dim)[:, :2]


def gml_polygons(path, in_crs):
    root = ET.parse(path).getroot()
    crs_values = {x.get("srsName") for x in root.iter() if x.get("srsName")}
    if not crs_values or any(not re.search(r"(?:[:/#]|^)" + in_crs.split(":")[-1] + "$", v) for v in crs_values):
        raise ValueError(f"unverified GML spatial reference {path.name} {crs_values}")
    out = []
    for poly in root.findall(".//{*}Polygon"):
        ext = poly.find("{*}exterior")
        geom = Polygon(ring(ext), [ring(hole) for hole in poly.findall("{*}interior")])
        out.append(geom if geom.is_valid else geom.buffer(0))
    return unary_union(out)


def mask_pixel_stats(paths, aoi, scene):
    shape = scene["grid_height_px"], scene["grid_width_px"]
    grid = rasterio.Affine.from_gdal(*scene["gdal_geotransform"])
    def warp(path, bands):
        with rasterio.open(path) as ds:
            out = np.zeros((len(bands), *shape), dtype="uint8")
            reproject(rasterio.band(ds, bands), out, dst_transform=grid, dst_crs=scene["projected_crs"],
                      src_nodata=None, dst_nodata=0, resampling=Resampling.nearest)
        return out
    det = warp(paths[0], [1])[0]
    valid = det > 0
    clouds = np.any(warp(paths[1], [1, 2]) > 0, axis=0)
    return valid.mean().item(), (clouds & valid).mean().item()


def pick(source, side, scene):
    aoi = box(*scene["bbox_projected_xyxy_m"])
    log_path = OUT / ("screen_" + side + ".json")
    log = {"aoi_sha256": HASH, "tile": "48RVQ", "candidates": [], "selected": None}
    post = side == "post"
    year, month = 2019, 7
    while (year, month) <= (2019, 12) if post else (year, month) >= (2015, 6):
        candidates = []
        for platform in ["A", "B"]:
            prefixes = source.listing(MGRS + f"S2{platform}_MSIL1C_{year:04}{month:02}", "/")
            for prefix in prefixes:
                pid = prefix.rstrip("/").rsplit("/", 1)[-1].removesuffix(".SAFE")
                parts = pid.split("_")
                dt = datetime.strptime(parts[2], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
                if ("20190724" <= parts[2][:8] <= "20191231") if post else parts[2][:8] <= "20190722":
                    candidates.append((dt, prefix, pid))
        # Products for one sensing time may have multiple processing versions. Prefer
        # earliest original processing generation, independent of cloud and brightness.
        by_time = {}
        for dt, prefix, pid in sorted(candidates, key=lambda c: c[2].split("_")[-1]):
            by_time.setdefault(dt, (prefix, pid))
        for dt in sorted(by_time, reverse=not post):
            prefix, pid = by_time[dt]
            stamp = dt.isoformat().replace("+00:00", "Z")
            items = source.listing(prefix, product=pid, date=stamp)
            is_old = int(pid.split("_")[3][1:]) < 400
            det_key = r"/MSK_DETFOO_B02\.gml$" if is_old else r"/MSK_DETFOO_B02\.jp2$"
            cloud_key = r"/MSK_CLOUDS_B00\.gml$" if is_old else r"/MSK_CLASSI_B00\.jp2$"
            paths = [source.asset(find_asset(items, pat), pid, stamp) for pat in (det_key, cloud_key)]
            if is_old:
                fp = gml_polygons(paths[0], scene["projected_crs"]).intersection(aoi)
                cloud = gml_polygons(paths[1], scene["projected_crs"]).intersection(fp)
                coverage, fraction = fp.area / aoi.area, cloud.area / aoi.area
            else:
                coverage, fraction = mask_pixel_stats(paths, aoi, scene)
            row = dict(product_id=pid, acquisition_utc=stamp, footprint_fraction=coverage,
                       cloud_fraction_of_aoi=fraction, native_mask=paths[1].name,
                       accepted=coverage >= 1 - 1e-8 and fraction < 0.20)
            log["candidates"].append(row)
            if row["accepted"]:
                log["selected"] = row
            dump(log_path, log)
            print(side, pid, f"footprint={coverage:.5f} cloud={fraction:.5f}", flush=True)
            if row["accepted"]:
                return row
        if post:
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        else:
            year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    dump(log_path, log)
    raise RuntimeError(f"No eligible {side} acquisition on the GCS mirror")


def bands(source):
    all_assets = []
    for side in ["pre", "post"]:
        row = json.loads((OUT / f"screen_{side}.json").read_text(encoding="utf-8"))["selected"]
        pid, date = row["product_id"], row["acquisition_utc"]
        items = source.listing(MGRS + pid + ".SAFE/", product=pid, date=date)
        patterns = [rf"/IMG_DATA/[^/]+_B{n:02}\.jp2$" for n in range(1, 13)]
        patterns.append(r"/MTD_MSIL1C\.xml$")
        for p in patterns:
            all_assets.append((find_asset(items, p), pid, date))
    nbytes = sum(int(asset["size"]) for asset, _, _ in all_assets)
    if nbytes > PRODUCT_LIMIT_BYTES:
        raise RuntimeError(f"Check combined budget before transfer: selected S2 assets {nbytes} bytes")
    print("S2 exact selected transfer bytes:", nbytes, flush=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for path in pool.map(lambda task: source.asset(*task), all_assets):
            print("verified", path.name, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["select", "bands"])
    args = parser.parse_args()
    aoifile = PREP / "aoi.json"
    if sha(aoifile) != HASH:
        raise ValueError("Frozen AOI hash does not match")
    scene = next(x for x in json.loads(aoifile.read_bytes())["scenes"] if x["scene"] == "shuicheng_landslide")
    source = Source()
    if args.phase == "select":
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda s: pick(source, s, scene), ["pre", "post"]))
    else:
        bands(source)


if __name__ == "__main__":
    main()
