"""Read-only catalog queries after independent AOI freeze; all phase date windows use Beijing time."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from shapely.geometry import shape
from flood_archives import query
from flood_catalog import search, N15

FREEZE = "e7d6fe51c128ef2a363b447b3140eb4d7870ec37b75f4cec9e4a3e9554ff7b2a"


def main():
    raw=(N15/"C/aoi_huarong.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=FREEZE:
        raise ValueError("AOI changed")
    region=shape(json.loads(raw)["scenes"][0]["geometry_wgs84"])
    periods={"pre":("2024-06-14T16:00:00Z","2024-07-04T15:59:59Z"),
             "post":("2024-07-05T16:00:00Z","2024-07-12T15:59:59Z")}
    results={"aoi_sha256":FREEZE,"queried_utc":datetime.now(timezone.utc).isoformat(),"results":[]}
    def perform(row):
        phase,start,end,provider=row
        if provider in ("ASF","CDSE"):
            return query((phase,start,end,provider,region))
        try:
            return dict(provider=provider,phase=phase,status="ok",rows=search(provider,region,start+"/"+end))
        except Exception as e:
            return dict(provider=provider,phase=phase,status="error",error=type(e).__name__)
    jobs=[(phase,*pair,p) for phase,pair in periods.items() for p in ("sentinel-1-rtc","sentinel-1-grd","CDSE","ASF")]
    with ThreadPoolExecutor(6) as pool:
        for row in pool.map(perform,jobs):
            results["results"].append(row)
            print(row["phase"],row["provider"],row["status"],[(r["id"],r["covered"],r.get("relative_orbit",r.get("orbit"))) for r in row.get("rows",[])],flush=True)
    (N15/"C/huarong_catalog.json").write_text(json.dumps(results,indent=2)+"\n",encoding="utf8",newline="\n")


if __name__=="__main__":
    main()
