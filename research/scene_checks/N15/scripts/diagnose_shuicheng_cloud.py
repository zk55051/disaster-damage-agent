"""Post hoc spatial association with the archived native cloud mask. No inference."""
import json
from pathlib import Path

import numpy as np
import rasterio
from shapely import intersects_xy

from select_shuicheng import HASH, OUT, PREP, RAW, gml_polygons, sha, dump


def main():
    if sha(PREP/"aoi.json") != HASH:
        raise ValueError("AOI hash mismatch")
    record=json.loads((OUT/"numbers.json").read_bytes())
    post=record["periods"]["post"]
    native=RAW/post["product"]/"MSK_CLOUDS_B00.gml"
    assets=json.loads((OUT/"input_manifest_s2.json").read_bytes())
    mask_path=OUT/"post_mask.tif"
    if sha(native)!=assets[str(native)]["sha256"] or sha(mask_path)!=post["mask_sha256"]:
        raise ValueError("input hash mismatch")
    cloud=gml_polygons(native,record["projected_crs"])
    with rasterio.open(mask_path) as r:
        arr=r.read(1)
        valid=np.isin(arr,[0,255])
        if not valid.all():
            raise ValueError("unexpected class")
        rr,cc=np.indices(r.shape)
        x,y=r.transform*(cc+.5,rr+.5)
        in_cloud=intersects_xy(cloud,x,y)
        pred=arr==255
        n=int(pred.sum())
        n_cloud=int(in_cloud.sum())
        overlap=int((pred & in_cloud).sum())
    diagnostics=dict(purpose="Descriptive post hoc co-location, excluded from frozen gates.",
        acquisition_utc=post["acquisition_utc"],product_id=post["product"],resolution_m=10,
        aoi_sha256=HASH, grid_crs=record["projected_crs"],method="centers on or inside the union of all product MSK_CLOUDS_B00 opaque/cirrus polygons, in native EPSG:32648",
        positive_pixels=n,cloud_mask_pixels_in_aoi=n_cloud,predicted_positive_centers_inside_cloud=overlap,
        predicted_positive_centers_outside_cloud=n-overlap, fraction_of_predicted_positive_centers_inside_cloud=overlap/n if n else None,
        associated_area_m2=overlap*100,cloud_file=str(native), cloud_sha256=sha(native), post_mask_sha256=sha(mask_path),
        interpretation="spatial association only; protocol, model, masks, and eligibility unchanged")
    dump(OUT/"cloud_diagnostic.json",diagnostics)
    print(overlap,n,diagnostics["fraction_of_predicted_positive_centers_inside_cloud"])


if __name__=="__main__":
    main()
