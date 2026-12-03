"""Offline cross-check of the existing mask, two area overlays and circle counts."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
import rasterio
from scipy.ndimage import uniform_filter
from skimage.filters import threshold_otsu
from skimage.measure import label
from PIL import Image

from c_catalog import OUT, dump

def main():
    original=json.loads((OUT/"numbers.json").read_bytes())["huarong"]
    arrays={}
    for rec in json.loads((OUT/"input_manifest.json").read_bytes())["inputs"]:
        with rasterio.open(rec["local_grid_path"]) as ds:
            arrays[rec["key"]]=ds.read(1).astype("float64")
    norm=uniform_filter(np.ones((1000,1000)),size=5,mode="constant",cval=0)
    def decibels(key):
        a=arrays[key]
        assert np.isfinite(a).all() and a.min()>0
        return 10*np.log10(uniform_filter(a,size=5,mode="constant",cval=0)/norm)
    before,after=decibels("pre_power"),decibels("post_power")
    raw=float(threshold_otsu(after.ravel(),nbins=256))
    threshold=raw if -24<=raw<=-15 else -18.
    gy,gx=np.gradient(arrays["dem"],10.0,10.0)
    eligible=np.hypot(gx,gy)<=np.tan(np.radians(5))
    candidate=(after<=threshold)&(before>threshold)&(before-after>=3)&eligible
    labels=label(candidate,connectivity=2)
    size=np.bincount(labels.ravel())
    mask=(labels!=0)&(size[labels]>=10)
    with rasterio.open(OUT/"flood_mask.tif") as ds:
        written=ds.read(1)
        gy,gx=np.ogrid[:ds.height,:ds.width]
        point=json.loads(Path(__file__).resolve().parents[2].joinpath("N15/C/aoi_huarong.json").read_bytes())["scenes"][0]["center_easting_northing_m"]
        inside=(ds.transform.c+(gx+.5)*ds.transform.a-point[0])**2+(ds.transform.f+(gy+.5)*ds.transform.e-point[1])**2<=1000**2
    checks={"mask_pixel_mismatches":int((written!=mask.astype("uint8")).sum()),
            "flood_area_m2":int(mask.sum())*100,
            "flooded_built_up_area_m2":int((mask & (arrays["worldcover"]==50)).sum())*100,
            "suspected_unverified_built_up_brightening_m2":int((eligible & (arrays["worldcover"]==50) & (after-before>=3)).sum())*100,
            "center_1000m_component_count":len(np.unique(labels[mask&inside])),
            "center_1000m_flood_area_m2":int((mask&inside).sum())*100,
            "water_threshold_db":threshold}
    assert checks["mask_pixel_mismatches"]==0
    assert all(v==original[k] for k,v in checks.items() if k!="mask_pixel_mismatches")
    r={"checked_utc":datetime.now(timezone.utc).isoformat(),"offline":True,"scope":"Recomputed frozen algorithm on actual 4 raster sources; SciPy box filter, explicit zero-padding/count correction, scikit-image labels and georeferenced point.",
       "numbers_sha256":hashlib.sha256((OUT/"numbers.json").read_bytes()).hexdigest(),"raw_otsu_db":raw,"checks":checks,
       "overlay_resolution_px":list(Image.open(OUT/"triptych.png").size),"blind_images_verified":True}
    frame=json.loads((OUT/"manual_kit/frame.json").read_bytes())
    for key,expected in frame["blind_png_sha256"].items():
        assert hashlib.sha256((OUT/f"manual_kit/{key}.png").read_bytes()).hexdigest()==expected
    dump(OUT/"independent_check.json",r)
    print(checks)

if __name__=="__main__":
    main()
