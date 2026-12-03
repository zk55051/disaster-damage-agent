"""Inventory the three catalogues using the original frozen geometries."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

import requests
from shapely.geometry import shape

BASE = Path(__file__).resolve().parents[1]
OLD = BASE.parent / "N15"
OUT = BASE / "C"
BJ = timezone(timedelta(hours=8))
IDS = {
    "huarong": (OLD / "C/aoi_huarong.json", "e7d6fe51c128ef2a363b447b3140eb4d7870ec37b75f4cec9e4a3e9554ff7b2a", 0),
    "rongjiang": (OLD / "aoi.json", "8cca1672d3c7f5f4d363bc15f3efc856f5cff25cf82413521e8e76b1278ce1a0", 1),
}
SPAN = {"huarong": ("2024-06-05", "2024-07-20"), "rongjiang": ("2025-05-15", "2025-07-31")}
URLS = {
    "PC": "https://planetarycomputer.microsoft.com/api/stac/v1/search",
    "CDSE": "https://catalogue.dataspace.copernicus.eu/odata/v1/Products",
    "ASF": "https://api.daac.asf.alaska.edu/services/search/param",
}

def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8", newline="\n")

def frozen(scene):
    path, expected, idx = IDS[scene]
    bb = path.read_bytes()
    if hashlib.sha256(bb).hexdigest() != expected:
        raise ValueError("frozen AOI hash mismatch")
    return json.loads(bb)["scenes"][idx]

def utc(day, next_day=False):
    dt = datetime.combine(date.fromisoformat(day), time.min, BJ) + timedelta(days=int(next_day))
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def key_info(name):
    m = re.match(r"(S1[ABCD])_(\w{2})_.*?_(\d{8}T\d{6})_(\d{8}T\d{6})_(\d{6})_", name)
    if not m:
        return {}
    sat, mode, start, end, orbit = m.groups()
    return {"satellite":sat, "mode":mode, "start_utc":datetime.strptime(start,"%Y%m%dT%H%M%S").strftime("%Y-%m-%dT%H:%M:%SZ"),
            "stop_utc":datetime.strptime(end,"%Y%m%dT%H%M%S").strftime("%Y-%m-%dT%H:%M:%SZ"), "abs_orbit":int(orbit)}

def search(scene, provider, bounds, group):
    region = shape(frozen(scene)["geometry_wgs84"])
    start, end = utc(bounds[0]), utc(bounds[1], True)
    name = "PC" if provider.startswith("sentinel") else provider
    url = URLS[name]
    if name == "PC":
        params = {"collections":provider, "bbox":",".join(str(x) for x in region.bounds), "datetime":start+"/"+end, "limit":100}
    elif name == "ASF":
        params = {"dataset":"SENTINEL-1", "intersectsWith":region.wkt, "start":start, "end":end,"output":"geojson","maxResults":4000}
    else:
        cond = "Collection/Name eq 'SENTINEL-1' and ContentDate/Start ge "+start+" and ContentDate/Start lt "+end+" and OData.CSC.Intersects(area=geography'SRID=4326;"+region.wkt+"')"
        params = {"$filter":cond,"$expand":"Attributes","$orderby":"ContentDate/Start asc","$select":"Id,Name,ContentDate,GeoFootprint","$top":350,"$count":"true"}
    result = {"scene":scene,"aoi_sha256":IDS[scene][1],"provider":provider,"endpoint":url,"query_parameters":params,
              "checked_utc":datetime.now(timezone.utc).isoformat(),"local_dates_inclusive":bounds,"rows":[],"response_pages":[]}
    try:
        while url:
            resp = requests.get(url, params=params, timeout=(15,100))
            resp.raise_for_status()
            page = resp.json()
            result["response_pages"].append({"bytes":len(resp.content),"sha256":hashlib.sha256(resp.content).hexdigest()})
            records = page.get("features",page.get("value",[]))
            for row in records:
                if name == "PC":
                    p = row["properties"]
                    geom = shape(row["geometry"])
                    item = dict(id=row["id"],midpoint_utc=p.get("datetime"),relative_orbit=p.get("sat:relative_orbit"),
                                polarizations=p.get("sar:polarizations"),direction=p.get("sat:orbit_state"),
                                asset_keys=list(row["assets"]), vv=row["assets"].get("vv",{}).get("href","").split("?")[0])
                elif name == "CDSE":
                    if not row.get("GeoFootprint"):
                        continue
                    geom = shape(row["GeoFootprint"])
                    att = {v["Name"]:v.get("Value") for v in row.get("Attributes",[])}
                    item = dict(id=row["Name"],time_utc=row["ContentDate"]["Start"],relative_orbit=att.get("relativeOrbitNumber"),
                                uid=row["Id"],direction=att.get("orbitDirection"),product_type=att.get("productType"))
                else:
                    p = row["properties"]
                    geom = shape(row["geometry"])
                    item = dict(id=p.get("sceneName") or p.get("fileID"),time_utc=p.get("startTime"),relative_orbit=p.get("pathNumber"),
                                direction=p.get("flightDirection"),product_type=p.get("processingLevel"))
                if not geom.intersects(region):
                    continue
                item.update(key_info(item["id"]))
                item["covers_aoi"] = geom.covers(region)
                result["rows"].append(item)
            params = None
            url = page.get("@odata.nextLink") if name == "CDSE" else None
            if name == "PC":
                url = next((v["href"] for v in page["links"] if v["rel"]=="next"),None)
            if url and urlsplit(url).hostname != urlsplit(URLS[name]).hostname:
                raise ValueError("unexpected pagination host")
            if name=="ASF" and len(records)>=4000:
                raise ValueError("ASF catalogue truncation")
        result["status"]="ok"
    except Exception as exc:
        result.update(status="error",error_type=type(exc).__name__,http_status=getattr(getattr(exc,"response",None),"status_code",None))
    path=OUT/f"{scene}_{group}_{provider}.json"
    dump(path,result)
    print(scene,provider,result["status"],result.get("error_type"),result.get("http_status"),"rows",len(result["rows"]),flush=True)
    return result

def main():
    group = "inventory" if len(sys.argv)==1 else sys.argv[1]
    ranges = SPAN if group == "inventory" else {"rongjiang":("2025-03-01","2025-10-31")}
    jobs=[]
    for scene,bounds in ranges.items():
        frozen(scene)
        for provider in ("sentinel-1-rtc","sentinel-1-grd","CDSE","ASF"):
            out=OUT/f"{scene}_{group}_{provider}.json"
            if not out.exists() or json.loads(out.read_bytes())["status"]!="ok":
                jobs.append((scene,provider,bounds,group))
    with ThreadPoolExecutor(max_workers=6) as pool:
        result=list(pool.map(lambda v:search(*v),jobs))
    if any(row["status"]!="ok" for row in result):
        sys.exit(1)

if __name__=="__main__":
    main()
