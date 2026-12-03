"""Build the frozen 10 m 14-channel input from raw L1C and a GLO-30 COG window."""
import io
import json
import math
import os
import re
import hashlib
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import rasterio
import requests
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, from_bounds
from skimage.io import imread

from select_shuicheng import HASH, OUT, PREP, RAW, dump, sha, utc

DEM_ID = "Copernicus_DSM_COG_10_N26_00_E104_00_DEM"
URL = f"https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com/{DEM_ID}/{DEM_ID}.tif"
WORK = Path("D:/dda/n15/work/shuicheng")


class RangeCache:
    blocksize = 262144

    def __init__(self):
        self.root = RAW / DEM_ID
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest = OUT / "input_manifest_dem.json"
        self.entries = json.loads(self.manifest.read_bytes()) if self.manifest.exists() else {}
        self.session = requests.Session()
        self.length = None
        self.block(0)

    def block(self, i):
        start = self.blocksize * i
        end = start + self.blocksize - 1
        if self.length:
            end = min(end, self.length - 1)
        path = self.root / f"{start}.bin"
        row = self.entries.get(str(path))
        if row and path.is_file() and sha(path) == row["sha256"]:
            self.length = row["source_total_bytes"]
            return path.read_bytes()
        with self.session.get(URL, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
                              timeout=(20, 60), stream=True) as r:
            r.raise_for_status()
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
            if r.status_code != 206 or not match or int(match[1]) != start:
                raise ValueError("DEM host did not honor AOI byte-range request")
            self.length = int(match[3])
            end = min(end, self.length - 1)
            if int(match[2]) != end:
                raise ValueError("unexpected content-range end")
            data = r.content
        if len(data) != end - start + 1:
            raise ValueError("short DEM byte range")
        temp = path.with_suffix(".part")
        temp.write_bytes(data)
        os.replace(temp, path)
        self.entries[str(path)] = dict(source_url=URL, product_id=DEM_ID, acquisition_utc=None,
            temporal_note="multi-temporal DSM; registry 2021 release; no single sensing timestamp",
            downloaded_utc=utc(), http_range_bytes_inclusive=[start,end], source_total_bytes=self.length,
            bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), path=str(path))
        dump(self.manifest, self.entries)
        return data


class WindowReader(io.RawIOBase):
    def __init__(self, cache):
        self.cache = cache
        self.pos = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = [0, self.pos, self.cache.length][whence] + offset
        if pos < 0:
            raise ValueError("negative seek")
        self.pos = pos
        return pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.cache.length - self.pos
        if n > 8_000_000:
            raise ValueError("unexpected whole-COG read")
        stop = min(self.cache.length, self.pos + n)
        chunks = []
        while self.pos < stop:
            i, j = divmod(self.pos, self.cache.blocksize)
            data = self.cache.block(i)
            k = min(stop-self.pos, len(data)-j)
            chunks.append(data[j:j+k])
            self.pos += k
        return b"".join(chunks)


def cut(ds, scene, pad=3):
    bounds = transform_bounds(scene["projected_crs"], ds.crs, *scene["bbox_projected_xyxy_m"])
    w = from_bounds(*bounds, ds.transform)
    left, top = math.floor(w.col_off)-pad, math.floor(w.row_off)-pad
    right, bottom = math.ceil(w.col_off + w.width)+pad, math.ceil(w.row_off + w.height)+pad
    window = Window(left, top, right-left, bottom-top).intersection(Window(0, 0, ds.width, ds.height))
    a = ds.read(1, window=window).astype("float32")
    return a, ds.window_transform(window)


def to_grid(arr, transform, src_crs, scene, dst_transform, size):
    dest = np.full((size,size), np.nan, "float32")
    reproject(arr, dest, src_transform=transform, src_crs=src_crs, src_nodata=np.nan,
              dst_transform=dst_transform, dst_crs=scene["projected_crs"], dst_nodata=np.nan,
              resampling=Resampling.bilinear)
    if not np.isfinite(dest).all():
        raise ValueError("source coverage is incomplete on projected evaluation grid")
    return dest


def terrain(scene, grid):
    cache = RangeCache()
    def opener(path, mode="rb"):
        if Path(path).name == "terrain.tif" and mode.startswith("r"):
            return WindowReader(cache)
        raise FileNotFoundError(path)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO"):
        with rasterio.open("terrain.tif", driver="GTiff", opener=opener) as src:
            a, t = cut(src, scene, pad=10)
            if src.nodata is not None:
                a[a==src.nodata] = np.nan
            srccrs = src.crs
    crs = scene["projected_crs"]
    nativegrid = rasterio.Affine(30, 0, grid.c-60, 0, -30, grid.f+60)
    native_size = math.ceil(scene["side_m"]/30)+4
    native = to_grid(a, t, srccrs, scene, nativegrid, native_size)
    dy, dx = np.gradient(native, 30, 30)
    slope = np.degrees(np.arctan(np.hypot(dx,dy)))
    return (to_grid(slope, nativegrid, crs, scene, grid, 400), to_grid(a, t, srccrs, scene, grid, 400))


def main():
    if sha(PREP / "aoi.json") != HASH:
        raise ValueError("AOI hash mismatch")
    scene = next(s for s in json.loads((PREP/"aoi.json").read_bytes())["scenes"] if s["scene"]=="shuicheng_landslide")
    grid = rasterio.Affine.from_gdal(*scene["gdal_geotransform"])
    slope, elevation = terrain(scene, grid)
    WORK.mkdir(parents=True, exist_ok=True)
    evidence = dict(aoi_sha256=HASH, dem_product_id=DEM_ID,
                    terrain_method="GLO-30 DSM to buffered 30 m UTM grid (bilinear), centered gradient in m/m, arctan in degrees; slope/DSM bilinear to fixed 10 m grid",
                    resampling="bilinear continuous bands, source DN zero excluded before warping", periods={})
    esa_band_order = ["B01","B02","B03","B04","B05","B06","B07","B08","B8A","B09","B10","B11","B12"]
    channel_order = [b for b in esa_band_order if b != "B8A"] + ["slope_deg", "elevation_m"]
    for side in ("pre","post"):
        row = json.loads((OUT/f"screen_{side}.json").read_bytes())["selected"]
        root = RAW / row["product_id"]
        xml = ET.parse(root/"MTD_MSIL1C.xml")
        q = float(xml.findtext(".//{*}QUANTIFICATION_VALUE"))
        offsets = {int(x.attrib["band_id"]): float(x.text) for x in xml.findall(".//{*}RADIO_ADD_OFFSET")}
        baseline = xml.findtext(".//{*}PROCESSING_BASELINE")
        if float(baseline) >= 4 and set(offsets) != set(range(13)):
            raise ValueError("processing baseline requires radiometric offsets")
        planes = []
        for channel in channel_order[:12]:
            paths = list(root.glob(f"*_{channel}.jp2"))
            if len(paths) != 1:
                raise ValueError(f"expected one input for {channel}")
            with rasterio.open(paths[0]) as src:
                radiance, transform = cut(src, scene)
                radiance[radiance==0] = np.nan
                offset = offsets.get(esa_band_order.index(channel), 0.0)
                values = 10000*(radiance + offset)/q
                planes.append(to_grid(values, transform, src.crs, scene, grid, 400))
        planes.extend([slope, elevation])
        path = WORK / f"{side}_14b.tif"
        temp = WORK / f"{side}_14b.part.tif"
        with rasterio.open(temp, "w", driver="GTiff", height=400,width=400,count=14,dtype="float32",
                           crs=scene["projected_crs"],transform=grid,interleave="pixel") as dst:
            for i, (ch,plane) in enumerate(zip(channel_order,planes),1):
                dst.write(plane,i)
                dst.set_band_description(i,ch)
        actual = imread(temp)
        if actual.shape != (400,400,14) or not np.array_equal(actual, np.moveaxis(np.stack(planes),0,-1)):
            raise ValueError("DORA's input reader disagrees with the prepared stack")
        os.replace(temp,path)
        evidence["periods"][side] = dict(**row, processing_baseline=baseline, quantification=q,
            radiometric_offsets_from_xml=offsets, shape_hwc=list(actual.shape), actual_input_reader="skimage.io.imread",
            path=str(path), sha256=sha(path), bytes=path.stat().st_size,
            bands={ch: dict(zip(("min","p05","p50","p95","max"),np.percentile(p,[0,5,50,95,100]).tolist())) for ch,p in zip(channel_order,planes)})
        dump(OUT/"stack_receipt.json",evidence)
        print(side, path, evidence["periods"][side]["sha256"],flush=True)


if __name__ == "__main__":
    main()
