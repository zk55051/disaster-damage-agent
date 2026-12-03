"""Independently verify the acquisition times screened across the full AOI."""
import hashlib
import json
from pathlib import Path

import requests
from shapely.geometry import shape

from select_shuicheng import HASH, OUT, PREP, RAW, Source, dump, sha


def main():
    if sha(PREP/"aoi.json") != HASH:
        raise ValueError("AOI hash mismatch")
    scene = json.loads((PREP/"aoi.json").read_bytes())["scenes"][0]
    geom = shape(scene["geometry_wgs84"])
    terms = ["Collection/Name eq 'SENTINEL-2'", "contains(Name,'_MSIL1C_')",
             "ContentDate/Start ge 2019-07-01T00:00:00Z", "ContentDate/Start lt 2019-08-01T00:00:00Z",
             f"OData.CSC.Intersects(area=geography'SRID=4326;{geom.wkt}')"]
    params = {"$filter":" and ".join(terms), "$top":1000, "$select":"Name,Id,ContentDate,GeoFootprint", "$orderby":"ContentDate/Start asc"}
    url = requests.Request("GET","https://catalogue.dataspace.copernicus.eu/odata/v1/Products",params=params).prepare().url
    source = Source()
    raw = source.get(url, RAW/"catalog"/"cdse_aoi_july_2019.json","CDSE L1C independent AOI catalogue",None)
    page = json.loads(raw.read_bytes())
    if "@odata.nextLink" in page:
        raise ValueError("unhandled catalogue pagination")
    acquisitions = []
    for p in page["value"]:
        name = p["Name"]
        stamp = name.split("_")[2]
        g = shape(p["GeoFootprint"])
        acquisitions.append(dict(product=name, catalog_sensing_start=p["ContentDate"]["Start"], sensing_id=stamp,
                                 tile=name.split("_")[5], relative_orbit=name.split("_")[4],
                                 covers_aoi=g.covers(geom)))
    screened = {row["product_id"].split("_")[2] for side in ("pre","post") for row in
                json.loads((OUT/f"screen_{side}.json").read_bytes())["candidates"]}
    in_windows = {p["sensing_id"] for p in acquisitions if p["sensing_id"][:8] not in {"20190723"}}
    pending = sorted(in_windows - screened)
    evidence = dict(aoi_sha256=HASH, checked_dates=["2019-07-01","2019-07-31"], acquisitions=acquisitions,
                    candidate_time_ids_screened=sorted(screened), additional_cdse_times=pending,
                    all_official_catalog_times_screened=not pending and bool(in_windows))
    dump(OUT/"catalog_crosscheck.json", evidence)
    print(len(acquisitions), "CDSE products, tiles",sorted({p["tile"] for p in acquisitions}), "extra times",pending, flush=True)
    if not evidence["all_official_catalog_times_screened"]:
        raise ValueError("catalogue discrepancy: review before accepting images")


if __name__ == "__main__":
    main()
