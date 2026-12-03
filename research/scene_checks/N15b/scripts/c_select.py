"""Select the deterministic pair and cross-check pass-level catalogue coverage."""
from c_catalog import BASE, IDS, OUT, dump, frozen, key_info
from datetime import datetime
from collections import defaultdict
import json

def inventory(scene, tag):
    passes={}
    for provider in ("sentinel-1-rtc","sentinel-1-grd","CDSE","ASF"):
        data=json.loads((OUT/f"{scene}_{tag}_{provider}.json").read_bytes())
        if data["status"]!="ok" or data["aoi_sha256"]!=IDS[scene][1]:
            raise RuntimeError("incomplete catalogue evidence")
        for r in data["rows"]:
            if not r.get("satellite"):
                r.update(key_info(r["id"]+"_"))
            if not r.get("satellite"):
                raise RuntimeError("unparsed catalogue identity: "+r["id"])
            key=(r["satellite"],r["abs_orbit"])
            one=passes.setdefault(key,dict(platform=key[0],absolute_orbit=key[1],relative_orbits=set(),times=[],sources=set(),product_ids=[]))
            if r.get("relative_orbit") is not None:
                one["relative_orbits"].add(int(r["relative_orbit"]))
            one["times"].append(r["start_utc"])
            one["sources"].add(provider)
            one["product_ids"].append(r["id"])
    result=[]
    for p in passes.values():
        if len(p["relative_orbits"])!=1:
            raise ValueError("conflicting or missing relative orbit")
        result.append(dict(platform=p["platform"],absolute_orbit=p["absolute_orbit"],relative_orbit=next(iter(p["relative_orbits"])),
                           utc_date=min(p["times"])[:10],catalogues=sorted(p["sources"]),first_acquisition_start_utc=min(p["times"]),
                           product_ids=sorted(set(p["product_ids"]))))
    return sorted(result,key=lambda r:r["first_acquisition_start_utc"])

def main():
    all_days=inventory("huarong","inventory")
    secondary=inventory("rongjiang","inventory")
    nearby=inventory("rongjiang","nearest")
    rtc=json.loads((OUT/"huarong_inventory_sentinel-1-rtc.json").read_bytes())["rows"]
    rtc.sort(key=lambda r:r["start_utc"])
    pre=[r for r in rtc if "2024-06-05"<=r["start_utc"][:10]<="2024-07-04"]
    post=[r for r in rtc if "2024-07-06"<=r["start_utc"][:10]<="2024-07-20"]
    after=next(r for r in post if any(q["relative_orbit"]==r["relative_orbit"] for q in pre))
    before=max((q for q in pre if q["relative_orbit"]==after["relative_orbit"]),key=lambda q:q["start_utc"])
    for v in [before,after]:
        assert v["covers_aoi"] and v["mode"]=="IW" and "VV" in v["polarizations"]
        relevant=next(p for p in all_days if p["absolute_orbit"]==v["abs_orbit"])
        assert len(relevant["catalogues"])==4
    assert not secondary
    closest_pre=[r for r in nearby if r["utc_date"]<"2025-05-15"][-3:]
    closest_post=[r for r in nearby if r["utc_date"]>"2025-07-31"][:3]
    event=datetime.fromisoformat("2025-06-24")
    for r in closest_pre+closest_post:
        r["days_from_event_local_date"]=(datetime.fromisoformat(r["utc_date"])-event).days
    dump(OUT/"pairing.json",dict(decision_origin="按 N15b 冻结协议执行",time_basis="Inclusive calendar dates in Asia/Shanghai; selected acquisitions fall on the same local and UTC dates.",
        huarong=dict(aoi_sha256=IDS["huarong"][1],passes=all_days,pre=before,post=after),
        rongjiang=dict(aoi_sha256=IDS["rongjiang"][1],passes_in_full_inventory=secondary,
                       all_product_crosscheck="CDSE and ASF (all Sentinel-1 product types), PC (RTC and GRD).",
                       nearby_only_dates=["2025-03-01","2025-10-31"],closest_before=closest_pre,closest_after=closest_post,
                       conclusion="该时段无可配对的 Sentinel-1 影像",eligibility=False)))

if __name__=="__main__":
    main()
