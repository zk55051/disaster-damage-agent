"""Read GVLM labels only after full-station inference. Output separate site/GSD metrics."""
import argparse
import json
import shutil
from contextlib import ExitStack
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import rasterio as rio
from pyproj import Geod
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window

from gvlm_prepare import EVIDENCE, NAME, PAGE, RAW, SITES, WORK, digest, write_json


def label_input(site):
    member = f"GVLM_1.1_8bit/{site}_China/label.tif"
    p = WORK/"evaluation_only"/site/"label.tif"
    p.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(RAW/NAME) as archive:
        entry=archive.getinfo(member)
        if not p.exists():
            temp=p.with_suffix(".tif.part")
            with archive.open(entry) as src,temp.open("wb") as dst:
                shutil.copyfileobj(src,dst,2**20)
            temp.replace(p)
        if p.stat().st_size != entry.file_size:
            raise ValueError("Invalid label file size")
    return p,{"source_url":PAGE,"product_id":member,"member":member,"path":str(p),"bytes":p.stat().st_size,
              "sha256":digest(p),"zip_crc32":f"{entry.CRC:08x}","acquired_utc":None,
              "time_note":"Event label; UTC imaging time not applicable."}


def area_by_row(ds):
    if ds.crs.is_projected:
        return np.full(ds.height,abs(ds.transform.determinant))
    if ds.crs.to_epsg()!=4326 or ds.transform.b or ds.transform.d:
        raise ValueError("Unexpected native grid; require explicit geodesic area calculation")
    geod=Geod(ellps="WGS84")
    result=[]
    for r in range(ds.height):
        x,y=ds.transform*(0,r)
        right,bottom=ds.transform*(1,r+1)
        area,_=geod.polygon_area_perimeter([x,right,right,x],[y,y,bottom,bottom])
        result.append(abs(area))
    return np.array(result)


def ratio(a,b):
    return float(a/b) if b else None


def reference_displacement(ds, native):
    if (ds.count!=1 or ds.crs is None or ds.crs.to_string()!=native["crs"] or
            (ds.width,ds.height)!=(native["width"],native["height"])):
        raise ValueError("Label/image size, CRS, or channel mismatch")
    relative=(~rio.Affine(*native["transform"]))*ds.transform
    errors=[np.hypot(*(np.array(relative*(c,r))-np.array((c,r)))) for c in (0,ds.width) for r in (0,ds.height)]
    maximum=float(max(errors))
    # Compare positions over the full raster, allowing only numerical roundoff
    # far below a sampling interval. Actual metadata is retained in the warp.
    if maximum>1e-6:
        raise ValueError(f"Label/image corner mismatch of {maximum} native pixels")
    return maximum


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("site",choices=SITES)
    ap.add_argument("mode",choices=("native","main_059","check_reference"))
    args=ap.parse_args()
    site,mode=args.site,args.mode
    if mode=="check_reference":
        lp,label=label_input(site)
        native=json.loads((EVIDENCE/"input_manifest.json").read_text("utf-8"))["sites"][site]["images"][0]
        with rio.open(lp) as ds:
            print(site,"label_profile",ds.count,ds.crs,ds.shape,list(ds.transform)[:6],ds.nodata,
                  "image_profile",native["crs"],native["height"],native["width"],native["transform"],flush=True)
            displacement=reference_displacement(ds,native)
            codes=set()
            for _,win in ds.block_windows(1):
                codes.update(int(v) for v in np.unique(ds.read(1,window=win)))
            label.update(nodata=ds.nodata,class_codes=sorted(codes),matches_native_grid=True,dtype=ds.dtypes[0],
                         maximum_corner_offset_in_native_pixels=displacement,affine=list(ds.transform)[:6])
        folder=EVIDENCE/site
        folder.mkdir(parents=True,exist_ok=True)
        write_json(folder/"evaluation_reference.json",label)
        print(site,"grid verified",label["class_codes"],"nodata",label["nodata"],flush=True)
        return
    case=EVIDENCE/site/mode
    receipt=json.loads((case/"inference.json").read_text("utf-8"))
    mask=Path(receipt["mask_path"])
    inputs=json.loads((EVIDENCE/"grid_verification.json").read_text("utf-8"))["grids"][site][mode]
    if (receipt["status"]!="complete" or receipt.get("site")!=site or receipt.get("mode")!=mode or
            [Path(s) for s in receipt["input_paths"]]!=[Path(row["path"]) for row in inputs] or
            receipt["identity"].split(":")[-2:]!=[row["sha256"] for row in inputs] or
            digest(mask)!=receipt["mask_sha256"]):
        raise ValueError("A verified complete inference is required")
    manifest=json.loads((EVIDENCE/"input_manifest.json").read_text("utf-8"))
    if not manifest["sites"][site]["overlap"]["all_17_excluded"]:
        raise ValueError("Site overlap not excluded")
    lp, label=label_input(site)
    counts=np.zeros(4,dtype=np.int64)
    area=np.zeros(4,dtype=np.float64)
    observed=set()
    with ExitStack() as stack:
        pred=stack.enter_context(rio.open(mask))
        expected=inputs[0]
        if (pred.count!=1 or pred.dtypes!=("uint8",) or pred.crs is None or
                pred.crs.to_string()!=expected["crs"] or
                (pred.width,pred.height)!=(expected["width"],expected["height"])):
            raise ValueError("Prediction does not match requested site and resolution")
        relative=(~rio.Affine(*expected["affine"]))*pred.transform
        offsets=[np.hypot(*(np.array(relative*(c,r))-(c,r))) for c in (0,pred.width) for r in (0,pred.height)]
        if max(offsets)>1e-6:
            raise ValueError("Prediction affine does not match the verified input grid")
        ys=stack.enter_context(rio.open(lp))
        native=manifest["sites"][site]["images"][0]
        label["maximum_corner_offset_in_native_pixels"]=reference_displacement(ys,native)
        if ys.count != 1:
            raise ValueError(f"Expected one label band, got {ys.count}")
        if ys.nodata in (0,1,255):
            raise ValueError(f"Ambiguous label NoData/class value: {ys.nodata}")
        # Out-of-footprint pixels receive a sentinel outside the allowed class set.
        vrt=stack.enter_context(WarpedVRT(ys,crs=pred.crs,transform=pred.transform,width=pred.width,
            height=pred.height,resampling=Resampling.nearest,dtype="int16",nodata=-1))
        weights=area_by_row(pred)
        for r in range(0,pred.height,256):
            win=Window(0,r,pred.width,min(256,pred.height-r))
            y=vrt.read(1,window=win)
            labels=np.unique(y)
            observed.update(int(v) for v in labels if v!=-1)
            if not set(labels).issubset({-1,0,1,255}) or {1,255}.issubset(observed):
                raise ValueError(f"Unexpected label codes {observed}")
            positive=y>0
            valid=y!=-1
            data=pred.read(1,window=win)
            if not np.isin(data,[0,255]).all():
                raise ValueError("Unexpected predicted code")
            yes=data>0
            for i,logical in enumerate([yes&positive,yes&~positive,~yes&positive,~yes&~positive]):
                by_row=np.count_nonzero(logical&valid,axis=1)
                counts[i]+=by_row.sum()
                area[i]+=np.dot(by_row,weights[r:r+int(win.height)])
        grid={"crs":pred.crs.to_string(),"width":pred.width,"height":pred.height,
              "transform":list(pred.transform)[:6],"valid_pixels":int(counts.sum()),
              "excluded_pixels":int(pred.width*pred.height-counts.sum())}
    if grid["valid_pixels"]==0:
        write_json(case/"assessment_failure.json",{"status":"unscorable","site":site,"mode":mode,
                   "reason":"empty valid intersection","grid":grid,"mask_sha256":receipt["mask_sha256"]})
        raise ValueError("No valid reference pixels in the requested prediction grid")
    tp,fp,fn,tn=map(int,counts)
    result={"site":site,"mode":mode,"event_date":SITES[site],"image_acquisitions_utc":[None,None],
            "input_receipt":"input_manifest.json","label":label,"label_codes":sorted(observed),
            "mask_sha256":receipt["mask_sha256"],"grid":grid,"tp":tp,"fp":fp,"fn":fn,"tn":tn,
            "precision":ratio(tp,tp+fp),"recall":ratio(tp,tp+fn),"f1":ratio(2*tp,2*tp+fp+fn),
            "iou":ratio(tp,tp+fn+fp),"predicted_m2":float(area[0]+area[1]),"reference_m2":float(area[0]+area[2]),
            "prediction_reference_area_ratio":ratio(area[0]+area[1],area[0]+area[2]),
            "area_method":"UTM grid determinant" if mode=="main_059" else "WGS84 geodesic area per native row"}
    write_json(case/"metrics.json",result)
    print(site,mode,{k:result[k] for k in ("precision","recall","f1","iou","prediction_reference_area_ratio")},flush=True)


if __name__=="__main__":
    main()
