"""Restrict archive access to six HR RGB files; audit footprints; prepare image-only grids."""
import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path
from zipfile import ZipFile

import rasterio as rio
from pyproj import Geod
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform

from gvlm_download import EVIDENCE, NAME, PAGE, RAW

WORK = Path("D:/dda/n15/work/gvlm")
SITES = {"Enshi":"2021-06-21", "Longchuan":"2019-06-13", "Wuxie":"2021-06-10"}
# Absolute angles from authors' ReadMe.pdf, including sites with incorrect printed hemispheres.
# Test every hemisphere combination to cover the literal and corrected center conservatively.
OLD = [
    ("A Luoi",107.321,16.406,7346,4096), ("Asakura",130.780,33.402,5632,3584),
    ("Askja",16.732,65.106,4151,2763), ("Big Sur",121.43,35.865,1748,1748),
    ("Chimanimani",32.870,19.818,10808,7424), ("Jiuzhaigou",103.787,33.288,5888,6313),
    ("Kaikoura",173.824,42.245,5376,4096), ("Kodagu",75.636,12.470,8704,6912),
    ("Kupang",123.645,10.206,1946,1319), ("Kurucasile",32.607,41.802,8192,4608),
    ("Los Lagos",72.384,43.384,8533,4077), ("Osh",73.308,40.605,8860,7193),
    ("Santa Catarina",49.604,27.075,4864,3072), ("Shimen",110.652,29.890,1861,1749),
    ("Taitung",120.909,22.851,3840,3840), ("Tbilisi",44.674,41.689,5588,5632),
    ("Tenejapa",92.551,16.809,7168,3072),
]
GEOD = Geod(ellps="WGS84")


def write_json(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8", newline="\n")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def dist(a,b):
    return GEOD.inv(*a,*b)[2]


def metadata(path):
    with rio.open(path) as ds:
        if not ds.crs or ds.count != 3 or ds.dtypes != ("uint8",)*3:
            raise ValueError(f"Expected referenced uint8 RGB: {path.name}")
        def lonlat(c,r):
            x,y = ds.transform * (c,r)
            lons,lats = transform(ds.crs, "EPSG:4326", [x], [y])
            return lons[0],lats[0]
        c,r = ds.width/2,ds.height/2
        center = lonlat(c,r)
        # Include samples along all four edges for projected or geographic source rasters.
        edge_px = [(v*ds.width/20, e*ds.height) for e in (0,1) for v in range(21)]
        edge_px += [(e*ds.width,v*ds.height/20) for e in (0,1) for v in range(21)]
        corners = [lonlat(x,y) for x,y in [(0,0),(ds.width,0),(ds.width,ds.height),(0,ds.height)]]
        return {"width":ds.width,"height":ds.height,"crs":ds.crs.to_string(),
                "transform":list(ds.transform)[:6],"wgs84_center":center,"wgs84_corners":corners,
                "max_center_edge_m":max(dist(center,lonlat(*p)) for p in edge_px),
                "center_ground_sample_m":[dist(center,lonlat(c+1,r)),dist(center,lonlat(c,r+1))],
                "bands":ds.count,"colorinterp":[v.name for v in ds.colorinterp],"nodata":ds.nodata,
                "tag_keys":list(ds.tags()),"acquired_utc":None,
                "time_note":"Exact acquisition time unverified; event and file modification times are excluded."}


def extract_inputs(zf, site):
    paths = []
    for i in (1,2):
        member = f"GVLM_1.1_8bit/{site}_China/img{i}_HR.tif"
        target = RAW / f"{site}_China" / f"img{i}_HR.tif"
        target.parent.mkdir(exist_ok=True)
        entry = zf.getinfo(member)
        if not target.exists():
            tmp = target.with_suffix(".tif.part")
            with zf.open(entry) as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src,dst,length=2**20)
            tmp.replace(target)
        if target.stat().st_size != entry.file_size:
            raise ValueError("Archive member size mismatch")
        paths.append({"path":str(target),"member":member,"product_id":member,"source_url":PAGE,
                      "bytes":entry.file_size,"sha256":digest(target),"zip_crc32":f"{entry.CRC:08x}",
                      **metadata(target)})
    return paths


def audit_site(ims):
    gaps = {}
    for name,lon,lat,w,h in OLD:
        # Source v1.0 center precision ranges from .001 to .01 degrees. A full
        # kilometre encloses rounding at .01 degree. Add 100 m for edge sampling.
        source_radius = .59 * math.hypot(w,h) / 2 + 1000
        bounds = []
        for im in ims:
            nearest = min(dist(im["wgs84_center"], (se*lon,sn*lat))
                          for se in (-1,1) for sn in (-1,1))
            bounds.append(nearest - source_radius - im["max_center_edge_m"] - 100)
        gaps[name] = min(bounds)
    return {"margin_m_by_v10_site":gaps,"nearest_v10":min(gaps,key=gaps.get),
            "all_17_excluded":all(v>0 for v in gaps.values())}


def prepare_pair(site, images):
    paths = [Path(im["path"]) for im in images]
    with rio.open(paths[0]) as ds:
        lon,lat = images[0]["wgs84_center"]
        epsg = (32600 if lat >= 0 else 32700) + int((lon+180)//6)+1
        crs = rio.crs.CRS.from_epsg(epsg)
        tr,width,height = calculate_default_transform(ds.crs,crs,ds.width,ds.height,*ds.bounds,resolution=.59)
    for i,path in enumerate(paths,1):
        dest = WORK / site / "main_059" / f"img{i}_HR.tif"
        dest.parent.mkdir(parents=True,exist_ok=True)
        if not dest.exists():
            partial = dest.with_suffix(".tif.part")
            with rio.open(path) as ds, rio.open(partial, "w", driver="GTiff", count=3,
                     dtype="uint8", crs=crs, transform=tr, height=height, width=width,
                     interleave="pixel", photometric="RGB", tiled=True, blockxsize=256, blockysize=256,
                     BIGTIFF="IF_SAFER") as out:
                for channel in (1,2,3):
                    reproject(rio.band(ds,channel),rio.band(out,channel),
                              resampling=Resampling.bilinear,num_threads=2,warp_mem_limit=128)
            partial.replace(dest)
    info = {"main_059":[str(WORK/site/"main_059"/f"img{i}_HR.tif") for i in (1,2)],
            "native":[str(p) for p in paths]}
    if any(images[0][key] != images[1][key] for key in ("crs","transform","width","height")):
        raise ValueError(f"Native co-registration requires review: {site}")
    return info


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--warp",action="store_true")
    args=ap.parse_args()
    archive=json.loads((EVIDENCE/"archive.json").read_text("utf-8"))
    report={"archive_sha256":archive["sha256"],"source_url":PAGE,"sites":{}}
    with ZipFile(RAW/NAME) as zf:
        for site,date in SITES.items():
            images=extract_inputs(zf,site)
            audit=audit_site(images)
            report["sites"][site]={"event_date":date,"images":images,"overlap":audit}
            print(site,images[0]["crs"],images[0]["wgs84_center"],audit["nearest_v10"],
                  min(audit["margin_m_by_v10_site"].values()),flush=True)
    write_json(EVIDENCE/"input_manifest.json",report)
    if args.warp:
        for site,data in report["sites"].items():
            if data["overlap"]["all_17_excluded"]:
                data["grids"]=prepare_pair(site,data["images"])
                print("warped",site,flush=True)
            write_json(EVIDENCE/"input_manifest.json",report)


if __name__=="__main__":
    main()
