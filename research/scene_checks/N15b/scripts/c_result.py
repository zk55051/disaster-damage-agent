"""Run unchanged N15 flood classification, then score Huarong inside the new 1,000 m circle."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image
import rasterio
from scipy import ndimage
from shapely.geometry import box, Point

from c_catalog import OUT, OLD, IDS, dump, frozen
from c_figures import make_figures
sys.path.insert(0,str(OLD/"scripts"))
from flood_analysis import classify, read_layer

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(name):
    return json.loads((OUT/name).read_bytes())

def main():
    begin,cpu=time.perf_counter(),time.process_time()
    utc=datetime.now(timezone.utc).isoformat()
    scene=frozen("huarong")
    assert frozen("rongjiang")["scene"]=="rongjiang_flood"
    pairing=read("pairing.json")
    records=[]
    arrays={}
    for key in ("pre_power","post_power","dem","worldcover"):
        info=read(f"{key}_input.json")
        ranges=read(info["source_range_manifest"])
        for v in ranges.values():
            path=Path(v["path"])
            if path.stat().st_size!=v["bytes"] or digest(path)!=v["sha256"]:
                raise RuntimeError("source block failed integrity check")
        grid_path=Path(info["local_grid_path"])
        assert digest(grid_path)==info["grid_sha256"]
        arrays[key]=read_layer(grid_path,scene)
        records.append(dict(key=key,**info,source_segments=len(ranges),duration_or_version={"worldcover":"ESA WorldCover 2021 v200 annual product",
            "dem":"GLO-30 multi-temporal DSM, no single acquisition date"}.get(key)))
    source_nbytes=sum(v["saved_source_bytes"] for v in records)
    manifest={"scene":"huarong","aoi_files":[dict(scene=k,path=str(v[0]),sha256=v[1]) for k,v in IDS.items()],
              "inputs":records,"source_range_payload_bytes":source_nbytes,"source_range_sha_note":"hashes identify fetched byte ranges, not full remote scenes",
              "catalogues":[dict(file=p.name,bytes=p.stat().st_size,sha256=digest(p)) for p in sorted(OUT.glob("*_*.json")) if "_inventory_" in p.name or "_nearest_" in p.name],
              "pairing_sha256":digest(OUT/"pairing.json")}
    dump(OUT/"input_manifest.json",manifest)
    receipt={}
    for phase in ("pre","post"):
        v=pairing["huarong"][phase]
        receipt[phase]=dict(id=v["id"],acquired_utc=v["start_utc"],acquisition_end_utc=v["stop_utc"],relative_orbit=v["relative_orbit"],
                            source=v["vv"],data_type="Sentinel-1A IW VV RTC",radiometry="terrain-flattened gamma naught intensity, linear power",
                            native_spacing_m=10)
    receipt["geometry_mask"]=("Used per-date RTC validity/nodata and positive finite linear power. The Microsoft collection describes shadow flagging, "
        "but both selected items expose no separate layover/shadow layer. No unavailable layover classification was inferred. "
        "All 1,000,000 AOI cells on both dates had valid positive VV.")
    receipt["upstream_rtc_metadata"]="https://planetarycomputer.microsoft.com/api/stac/v1/collections/sentinel-1-rtc"
    receipt["actual_asset_keys"]={s:pairing["huarong"][s]["asset_keys"] for s in ("pre","post")}
    receipt["aoi_sha256"]=IDS["huarong"][1]
    assert all(np.all(np.isfinite(arrays[s+"_power"]) & (arrays[s+"_power"]>0)) for s in ("pre","post"))
    dump(OUT/"acquisition.json",receipt)
    alg_start=time.perf_counter()
    n=scene["grid_height_px"]
    stats,pre,post,flood,suspect,observed,built=classify(arrays["pre_power"],arrays["post_power"],arrays["dem"],arrays["worldcover"],
        np.ones((n,n),bool),scene["pixel_size_m"],(n/2,n/2))
    alg_time=time.perf_counter()-alg_start
    # The prior optional 500 m diagnostic is not the N15b national-case decision.
    stats={k:v for k,v in stats.items() if not k.startswith("center_500m")}
    row,col=np.ogrid[:n,:n]
    within=((row+.5-n/2)*10)**2+((col+.5-n/2)*10)**2<=1000**2
    regions,count=ndimage.label(flood,np.ones((3,3),bool))
    ids=np.unique(regions[within & flood])
    grid=rasterio.Affine.from_gdal(*scene["gdal_geotransform"])
    maskfile=OUT/"flood_mask.tif"
    with rasterio.open(maskfile,"w",driver="GTiff",height=n,width=n,count=1,crs=scene["projected_crs"],
                       transform=grid,dtype="uint8",nodata=255,compress="deflate") as ds:
        ds.write(np.where(observed,flood,255).astype("uint8"),1)
        ds.set_band_description(1,"0 nonflood including slope exclusions; 1 flood; 255 unobserved")
    stats.update(aoi_sha256=IDS["huarong"][1],center_lon_lat=scene["center_lon_lat"],pixel_spacing_m=10,pixel_area_m2=100,
                 center_1000m_component_count=int(len(ids)),center_1000m_flood_area_m2=int((within & flood).sum()*100),
                 center_1000m_observed_area_m2=int((within & observed).sum()*100),
                 center_rule="A surviving 8-neighbour component has a cell center in the 1,000 m UTM circle around the published point (N15 cell-center convention).",
                 video_eligible=bool(stats["flood_area_m2"]>0 and len(ids)>0),acquisitions=receipt,
                 classification_wall_s=alg_time,flood_mask_sha256=digest(maskfile),method="N15 classical VV change detector independent of DORA",
                 reused_n15_classifier_sha256=digest(OLD/"scripts/flood_analysis.py"),
                 method_details="5x5 normalized mean in linear gamma0 power, then 10 log10; AOI-wide valid post-date 256-bin Otsu, [-24,-15] or -18 dB; post <= cutoff, pre > cutoff and pre - post >=3 dB; finite slope <=5 degrees; eight-neighbour components >=10 pixels. WorldCover class 50. Separate unverified brightening >=3 dB on eligible built-up cells.",
                 gpu_used=False,gpu_peak_bytes=None)
    assert count==stats["retained_component_count"]
    make_figures(OUT,pre,post,flood,built,observed,scene,stats,receipt)
    with rasterio.open(maskfile) as ds:
        disk=ds.read(1)
        assert np.array_equal(disk==1,flood)
        assert int((disk==1).sum())*abs(ds.transform.a*ds.transform.e)==stats["flood_area_m2"]
    assert Image.open(OUT/"triptych.png").size==(1920,1080)
    assert set(p.name for p in (OUT/"manual_kit").iterdir())=={"pre.png","post.png","frame.json","勾画说明.md"}
    # Count connected-component extents intersecting the *geometric* circle as an independent boundary check.
    rr,cc=np.where(flood)
    footdist=np.hypot(np.maximum(np.abs(rr+.5-n/2)-.5,0)*10,np.maximum(np.abs(cc+.5-n/2)-.5,0)*10)
    intersect_ids=np.unique(regions[rr[footdist<=1000],cc[footdist<=1000]])
    stats["independent_disk_boundary_check"]={"using_projected_pixel_footprints":True,"nearest_flood_pixel_footprint_m":float(footdist.min()) if len(rr) else None,
        "intersecting_component_count":int(len(intersect_ids)),"agrees_on_eligibility":bool(len(intersect_ids)>0)==bool(len(ids)>0)}
    stats["triptych_sha256"]=digest(OUT/"triptych.png")
    stats.update(total_wall_s_with_hashes_figures_and_checks=time.perf_counter()-begin,total_cpu_s=time.process_time()-cpu)
    r=pairing["rongjiang"]
    r.update(post_window=["2025-06-24","2025-07-08"],pre_window=["2025-05-15","2025-06-19"],inventory_window=["2025-05-15","2025-07-31"],
             availability="冻结 AOI 在 78 天内三目录均无 Sentinel-1 成像记录，最近灾前、灾后过境距 6 月 24 日分别为 52、44 天。本案单靠 Sentinel-1 无法提供应急时间窗内的县城洪水图。该结论限此 AOI 和时段。",
             radar_pair=None,actual_threshold_db=None,flood_area_m2=None,flooded_built_up_area_m2=None,suspected_unverified_built_up_brightening_m2=None,
             center_500m_component_count=None,classification_wall_s=None,mask=None,figure=None)
    dump(OUT/"numbers.json",dict(stage="C",status="completed",execution_started_utc=utc,execution_ended_utc=datetime.now(timezone.utc).isoformat(),
        huarong=stats,rongjiang=r,manual_kit="manual_kit",manual_comparison=None,
        derived_outputs={str(p.relative_to(OUT)):dict(sha256=digest(p),bytes=p.stat().st_size) for p in [maskfile,OUT/"triptych.png",*sorted((OUT/"manual_kit").iterdir())]}))
    print({k:stats[k] for k in ("video_eligible","center_1000m_component_count","flood_area_m2","flooded_built_up_area_m2","suspected_unverified_built_up_brightening_m2","water_threshold_db","classification_wall_s")},flush=True)

if __name__=="__main__":
    main()
