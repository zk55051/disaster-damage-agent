"""Metadata-only search. Reject partial footprints and retain every date candidate."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from shapely.geometry import shape

N15 = Path(__file__).resolve().parents[1]
AOI_HASH = "8cca1672d3c7f5f4d363bc15f3efc856f5cff25cf82413521e8e76b1278ce1a0"
PC = "https://planetarycomputer.microsoft.com/api/stac/v1"


def search(collection, region, interval=None):
    params = {"collections": collection, "bbox": ",".join(map(str, region.bounds)), "limit": 100}
    if interval:
        params["datetime"] = interval
    response = requests.get(PC + "/search", params=params, timeout=45)
    response.raise_for_status()
    page = response.json()
    if any(link["rel"] == "next" for link in page.get("links", [])):
        raise RuntimeError("Catalog pagination required")
    rows = []
    for item in page["features"]:
        props = item["properties"]
        coverage = shape(item["geometry"]).covers(region)
        assets = {key: asset["href"].split("?")[0] for key, asset in item["assets"].items()
                  if urlsplit(asset["href"]).scheme == "https" and key != "thumbnail"}
        rows.append(dict(id=item["id"], collection=collection, covered=coverage,
                         utc=props.get("datetime") or props.get("start_datetime"), end_utc=props.get("end_datetime"),
                         relative_orbit=props.get("sat:relative_orbit"), direction=props.get("sat:orbit_state"),
                         mode=props.get("sar:instrument_mode"), pols=props.get("sar:polarizations"),
                         properties={k:v for k,v in props.items() if k.startswith("s1:") or k.startswith("sar:")},
                         assets=assets))
    return sorted(rows, key=lambda row:(row["utc"] or "",row["id"]))


def main():
    aoi_bytes = (N15 / "aoi.json").read_bytes()
    if hashlib.sha256(aoi_bytes).hexdigest() != AOI_HASH:
        raise ValueError("Frozen AOI changed")
    aoi = json.loads(aoi_bytes)["scenes"][1]
    region = shape(aoi["geometry_wgs84"])
    receipt = dict(aoi_sha256=AOI_HASH, queried_utc=datetime.now(timezone.utc).isoformat(), radar={}, static={})
    output = N15 / "C" / "catalog.json"
    output.parent.mkdir(exist_ok=True)
    for collection in ("sentinel-1-rtc", "sentinel-1-grd"):
        receipt["radar"][collection] = {}
        for phase, interval in [("pre","2025-06-01T00:00:00Z/2025-06-19T23:59:59Z"),
                                ("post","2025-06-24T00:00:00Z/2025-06-30T23:59:59Z")]:
            rows = search(collection, region, interval)
            receipt["radar"][collection][phase] = rows
            print(collection, phase, [(r["id"], r["utc"],r["relative_orbit"],r["covered"]) for r in rows], flush=True)
            output.write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf8",newline="\n")
    for collection, date in [("esa-worldcover","2021-01-01T00:00:00Z/2021-12-31T23:59:59Z"),
                             ("cop-dem-glo-30",None)]:
        rows = search(collection, region, date)
        receipt["static"][collection] = rows
        print(collection, [(r["id"],r["covered"]) for r in rows],flush=True)
        output.write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf8",newline="\n")


if __name__ == "__main__":
    main()
