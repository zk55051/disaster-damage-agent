"""Cross-check time windows against the mission archive and ASF before applying fallback."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
from shapely.geometry import shape

from flood_catalog import AOI_HASH, N15


def query(task):
    phase, start, end, provider, region = task
    if provider == "ASF":
        url = "https://api.daac.asf.alaska.edu/services/search/param"
        params = dict(dataset="SENTINEL-1", processingLevel="GRD_HD", beamMode="IW", intersectsWith=region.wkt,
                      start=start,end=end,output="geojson",maxResults=250)
    else:
        url = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
        filters = ["Collection/Name eq 'SENTINEL-1'", "contains(Name,'_IW_GRDH_')",
                   f"ContentDate/Start ge {start}", f"ContentDate/Start le {end}",
                   "OData.CSC.Intersects(area=geography'SRID=4326;" + region.wkt + "')"]
        params = {"$filter": " and ".join(filters), "$top":100,"$select":"Name,Id,ContentDate,GeoFootprint,ContentLength",
                  "$orderby":"ContentDate/Start asc"}
    try:
        response = requests.get(url,params=params,timeout=(10,30))
        response.raise_for_status()
        page = response.json()
        if "@odata.nextLink" in page:
            raise RuntimeError("pagination required")
        if provider == "ASF":
            rows = []
            for feature in page["features"]:
                p = feature["properties"]
                rows.append(dict(id=p.get("sceneName",p.get("fileID")), utc=p.get("startTime"),pols=p.get("polarization"),
                                 orbit=p.get("pathNumber"), mode=p.get("beamModeType"), direction=p.get("flightDirection"),
                                 covered=shape(feature["geometry"]).covers(region),mb=p.get("sizeMB")))
        else:
            rows = [dict(id=p["Name"],uid=p["Id"],utc=p["ContentDate"]["Start"],bytes=p["ContentLength"],
                         covered=shape(p["GeoFootprint"]).covers(region)) for p in page["value"]]
        return {"provider":provider,"phase":phase,"url":response.url,"rows":rows,"status":"ok"}
    except Exception as e:
        return dict(provider=provider,phase=phase,status="error",error=type(e).__name__,
                    http_status=getattr(getattr(e,"response",None),"status_code",None))


def main():
    b = (N15/"aoi.json").read_bytes()
    if hashlib.sha256(b).hexdigest()!=AOI_HASH:
        raise ValueError("AOI identity")
    region=shape(json.loads(b)["scenes"][1]["geometry_wgs84"])
    periods={"pre":("2025-06-01T00:00:00Z","2025-06-19T23:59:59Z"),
             "post":("2025-06-24T00:00:00Z","2025-06-30T23:59:59Z")}
    tasks=[(phase,*pair,provider,region) for phase,pair in periods.items() for provider in ("ASF","CDSE")]
    with ThreadPoolExecutor(4) as pool:
        results=list(pool.map(query,tasks))
    evidence=dict(checked_utc=datetime.now(timezone.utc).isoformat(),aoi_sha256=AOI_HASH,results=results)
    (N15/"C/flood_archives.json").write_text(json.dumps(evidence,indent=2)+"\n",encoding="utf8",newline="\n")
    for r in results:
        print(r["provider"],r["phase"],r["status"],r.get("http_status"),[(x["id"],x.get("orbit"),x["covered"]) for x in r.get("rows",[])])


if __name__ == "__main__":
    main()
