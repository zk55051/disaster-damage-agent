"""Cross-check missing cases with unfiltered Sentinel-1 acquisitions and inclusive time-zone margins."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
import requests
from shapely.geometry import shape
from flood_catalog import AOI_HASH, N15
from huarong_catalog import FREEZE


def run(arg):
    scene,phase,aoi,start,end=arg
    filter_text=" and ".join(["Collection/Name eq 'SENTINEL-1'",f"ContentDate/Start ge {start}",
                 f"ContentDate/Start le {end}","OData.CSC.Intersects(area=geography'SRID=4326;"+aoi.wkt+"')"])
    base="https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
    params={"$filter":filter_text,"$select":"Name,ContentDate","$top":100,"$count":"true"}
    resp=requests.get(base,params=params,timeout=40)
    resp.raise_for_status()
    data=resp.json()
    return dict(scene=scene,phase=phase,window=[start,end],url=resp.url,count=data["@odata.count"],
                ids=[r["Name"] for r in data["value"]],next_page="@odata.nextLink" in data)


def main():
    orig=(N15/"aoi.json").read_bytes()
    fallback=(N15/"C/aoi_huarong.json").read_bytes()
    assert hashlib.sha256(orig).hexdigest()==AOI_HASH and hashlib.sha256(fallback).hexdigest()==FREEZE
    r=shape(json.loads(orig)["scenes"][1]["geometry_wgs84"])
    h=shape(json.loads(fallback)["scenes"][0]["geometry_wgs84"])
    jobs=[("rongjiang","pre",r,"2025-05-31T16:00:00Z","2025-06-19T23:59:59Z"),
          ("rongjiang","post",r,"2025-06-23T16:00:00Z","2025-06-30T23:59:59Z"),
          ("huarong","post",h,"2024-07-05T09:48:00Z","2024-07-12T23:59:59Z")]
    with ThreadPoolExecutor(3) as pool:
        rows=list(pool.map(run,jobs))
    (N15/"C/broad_gap_check.json").write_text(json.dumps(dict(checked_utc=datetime.now(timezone.utc).isoformat(),results=rows),indent=2)+"\n",encoding="utf8",newline="\n")
    for row in rows:
        print(row["scene"],row["phase"],row["count"],row["ids"][:5],flush=True)


if __name__=="__main__":
    main()
