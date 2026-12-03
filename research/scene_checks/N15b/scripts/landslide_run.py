"""N15b B. Run only the frozen release inputs and frozen Shuicheng stacks."""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from shapely import intersects_xy
from skimage.io import imread

WORKSPACE = Path(__file__).resolve().parents[3]
PREP = WORKSPACE / "prep"
OUT = PREP / "N15b" / "B"
PRIOR = PREP / "N15" / "B"
BASE = Path("D:/dda/n15")
WORK = BASE / "n15b" / "work" / "B"
NATIVE = BASE / "n15b" / "out" / "B"
DORA = WORKSPACE / "disaster-damage-agent" / "third_party" / "DORA"
PERC = DORA / "dora" / "tools" / "perception.py"
PIN = "0463254facde24302fa4fef360975f6d1f195eee"
PINS = {"pre": "4fe5402ce8275a9ba4d5da6f0d77a654e0d5c0f3ebf0539816f0f7ffa07391ab",
        "post": "cd0ef15c3b4946f936422be3ef1831622bfec9038d448bd9aa1038d08a05c90b"}
PHASES = ("pre", "post")
REGIONS = ("Japan_Region1", "Japan_Region2")
BANDS = tuple(f"B{i:02d}" for i in range(1,13)) + ("slope", "elevation")
MANIFEST = WORKSPACE / "DORA" / "data" / "manifest.json"
AOI = PREP / "N15" / "aoi.json"


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def dump(name, obj):
    dest = OUT / name
    tmp = dest.with_suffix(".part")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(dest)


def identity(path, expected):
    path = Path(path)
    actual = sha(path)
    if actual != expected:
        raise ValueError("Source identity mismatch: " + path.name)
    return dict(path=str(path), bytes=path.stat().st_size, sha256=actual)


def fixed_constants():
    fn = next(n for n in ast.parse(PERC.read_text(encoding="utf-8")).body
              if isinstance(n, ast.FunctionDef) and n.name == "landslide4sense_sliding_infer")
    return {n.targets[0].id: ast.literal_eval(n.value) for n in fn.body
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
            and n.targets[0].id in {"band_mean", "norm_mean", "norm_std"}}


def metadata(ds):
    gcps, gcrs = ds.gcps
    return dict(shape=list(ds.shape), bands=ds.count, dtypes=list(ds.dtypes), crs=str(ds.crs) if ds.crs else None,
                transform=list(ds.transform.to_gdal()), gcps=len(gcps), gcp_crs=str(gcrs) if gcrs else None,
                has_rpcs=ds.rpcs is not None, nodata=ds.nodata,
                descriptions=list(ds.descriptions), units=list(ds.units))


def tool(fn, *args):
    result = json.loads((fn if callable(fn) else fn.fn)(*args))
    if "error" in result or result.get("status") == "stub":
        raise RuntimeError("Fixed tool failed: " + str(result.get("error", "stub")))
    return result


def reference(region, refdir, release, concat, manifest):
    paths, expected_arrays, valid_masks = [], [], []
    for component, count in (("sentinel",12), ("slope",1), ("dem",1)):
        filename = f"{region}_{component}.tif"
        product = "images/landslide4sense/" + filename
        rec = release[product]
        path = refdir / filename
        item = identity(path, rec["sha256"])
        if item["bytes"] != rec["bytes"]:
            raise ValueError("Reference length mismatch")
        with rasterio.open(path) as ds:
            if ds.count != count:
                raise ValueError("Unexpected band packing: " + filename)
            a = ds.read()
            expected_arrays.append(a)
            valid_masks.append((ds.read_masks()!=0) & np.isfinite(a))
            desc = metadata(ds)
            date_tags = {k: v for k,v in ds.tags().items() if any(w in k.lower() for w in ("date","acqui","sens","time"))}
        manifest["reference_files"].append(dict(**item, product_id=product,
            source_url="https://huggingface.co/datasets/Kingdrone-Junjue/DORA/resolve/v1.1/"+product,
            acquisition_utc=None, date_note="No verified sensing UTC in release manifest.", date_metadata=date_tags,
            manifest_bytes=rec["bytes"], manifest_sha256=rec["sha256"], metadata=desc,
            exposed="image pixel values and raster metadata only"))
        paths.append(str(path))
    result = tool(concat, paths, "bands")
    path = Path(result["output_path"])
    if not path.resolve().is_relative_to(NATIVE) or result["bands"] != 14:
        raise ValueError("Unexpected concatenation output")
    packed = np.concatenate(expected_arrays)
    reader = imread(path)
    if not np.array_equal(reader, np.moveaxis(packed,0,-1), equal_nan=True):
        raise ValueError("Fixed model reader and registered source bands disagree")
    with rasterio.open(path) as ds:
        desc = metadata(ds)
    return path, packed, np.concatenate(valid_masks), dict(concat=result, metadata=desc,
                            sha256=sha(path), reader_verified=True)


def infer(key, stack, seg, common_valid):
    before = sha(stack)
    output = OUT / f"{key}_mask.tif"
    receipt_path = OUT / f"{key}_call.json"
    if receipt_path.exists():
        rec = read(receipt_path)
        if rec["input_sha256"] != before or rec["mask_sha256"] != sha(output) or rec["device"] != "cpu":
            raise ValueError("Inconsistent previous fixed call")
        return rec
    begin=time.perf_counter()
    result=tool(seg,str(stack))
    elapsed=time.perf_counter()-begin
    path=Path(result["mask_path"])
    if not path.resolve().is_relative_to(NATIVE) or result.get("tool")!="seg.landslide_ms" or result["_meta"].get("gpu_slot")!="cpu":
        raise ValueError("Unexpected native result")
    with rasterio.open(stack) as src:
        if path.suffix.lower() == ".tif":
            with rasterio.open(path) as native:
                if (native.crs,native.transform,native.shape)!=(src.crs,src.transform,src.shape):
                    raise ValueError("Mask georeferencing mismatch")
                values=native.read(1)
            shutil.copyfile(path,output)
        else:
            if src.crs or path.suffix.lower() != ".png":
                raise ValueError("Unexpected format for reference mask")
            values=np.asarray(Image.open(path))
            with rasterio.open(output,"w",driver="GTiff",height=src.height,width=src.width,
                               count=1,dtype="uint8") as dst:
                dst.write(values,1)
        if values.shape != src.shape or not np.isin(values,[0,255]).all():
            raise ValueError("Unexpected classification values")
    pos=values==255
    valid_total=int(common_valid.sum())
    rec=dict(input_path=str(stack),input_sha256=before,mask_path=str(output),mask_sha256=sha(output),
        native_mask=str(path),native_sha256=sha(path),native_format=path.suffix,device="cpu",elapsed_s=elapsed,
        forward_ms=result["_meta"]["forward_ms"],pixel_count=values.size,positive_pixels=int(pos.sum()),
        positive_fraction=float(pos.mean()),valid_pixel_count=valid_total,
        valid_positive_pixels=int((pos & common_valid).sum()),valid_positive_fraction=float((pos & common_valid).sum()/valid_total))
    dump(receipt_path.name,rec)
    return rec


def get_sources(manifest):
    stack_receipt = read(PRIOR/"stack_receipt.json")
    frozen = read(PRIOR/"numbers.json")
    manifest["aoi"] = identity(AOI,frozen["aoi_sha256"])
    s2_assets = read(PRIOR/"input_manifest_s2.json")
    inputs={}
    clouds={}
    for side in PHASES:
        info=stack_receipt["periods"][side]
        path=Path(info["path"])
        if info["sha256"]!=PINS[side]:
            raise ValueError("N15 receipt differs from frozen hash")
        inputs[side]=path
        rec=identity(path,PINS[side])
        cpath=BASE/"raw"/"shuicheng"/info["product_id"]/info["native_mask"]
        cm=s2_assets[str(cpath)]
        clouds[side]=cpath
        cloud_id=identity(cpath,cm["sha256"])
        manifest["shuicheng"][side]=dict(stack=rec,product_id=info["product_id"],acquisition_utc=info["acquisition_utc"],
            source="N15 Sentinel-2B L1C + GLO-30 slope and elevation; original receipts referenced below",
            cloud=dict(**cloud_id,product_id=cm["product_id"],acquisition_utc=cm["acquisition_utc"],source_url=cm["source_url"]))
    manifest["prior_evidence"]={n:dict(path=str(PRIOR/n),sha256=sha(PRIOR/n)) for n in
        ("stack_receipt.json","input_manifest_s2.json","input_manifest_dem.json","inference.json",
         "numbers.json","cloud_diagnostic.json","reference_decision.json","shuicheng_triptych.png")}
    return inputs,clouds


def sc_arrays(path,cloud):
    sys.path.insert(0,str(PREP/"N15"/"scripts")) if str(PREP/"N15"/"scripts") not in sys.path else None
    from select_shuicheng import gml_polygons
    with rasterio.open(path) as ds:
        a=ds.read()
        valid=(ds.read_masks()!=0) & np.isfinite(a)
        rr,cc=np.indices(ds.shape)
        x,y=ds.transform*(cc+0.5,rr+0.5)
        inside=intersects_xy(gml_polygons(cloud,str(ds.crs)),x,y)
        return a,valid,inside


def stats(rows):
    return dict(n=int(rows.size),mean=float(rows.mean(dtype=np.float64)),std=float(rows.std(dtype=np.float64,ddof=0)))


def assess(side,path,mask_path,cloud_mask):
    sc=read(AOI)["scenes"][0]
    x0,y0=sc["center_easting_northing_m"]
    with rasterio.open(path) as ds, rasterio.open(mask_path) as pred:
        t=ds.transform
        if (ds.crs,t,ds.shape)!=(pred.crs,pred.transform,pred.shape) or list(t.to_gdal())!=sc["gdal_geotransform"]:
            raise ValueError("Frozen grid mismatch")
        if t.b or t.d or t.a!=10 or t.e!=-10:
            raise ValueError("Unsupported frozen grid")
        px,py=t*(np.indices(ds.shape)[1]+0.5,np.indices(ds.shape)[0]+0.5)
        pos=pred.read(1)==255
    circle=np.hypot(px-x0,py-y0)<=150
    distance=np.hypot(np.maximum(np.abs(px-x0)-5,0),np.maximum(np.abs(py-y0)-5,0))
    cnt=int(pos.sum())
    within=int((pos & circle).sum())
    cl=int((pos & cloud_mask).sum())
    return dict(period=side,mask_path=str(mask_path),mask_sha256=sha(mask_path),resolution_m=10,
        positive_pixels=cnt,positive_area_m2=100*cnt,within_150m_center_area_m2=100*within,
        outside_150m_center_area_m2=100*(cnt-within),cloud_pixels=int(cloud_mask.sum()),
        predicted_positive_centers_inside_cloud=cl,fraction_of_positive_inside_cloud=cl/cnt if cnt else None,
        nearest_positive_footprint_distance_m=float(distance[pos].min()) if cnt else None,
        prediction_to_published_reference_area_ratio=100*cnt/320000)


def run(refdir, resume=False):
    start=time.perf_counter()
    OUT.mkdir(parents=True,exist_ok=True)
    WORK.mkdir(parents=True,exist_ok=True)
    revision=subprocess.check_output(["git","-C",str(DORA),"rev-parse","HEAD"],text=True).strip()
    if revision != PIN:
        raise ValueError("Unexpected fixed source version")
    weights=read(PREP/"N15"/"weight_receipt.json")["files"][0]
    w=identity(weights["path"],weights["sha256"])
    manifest=dict(protocol="按 N15b 冻结协议执行",reference_files=[],shuicheng={},
        weight={**w,"source_url":weights["source_url"],"product_id":weights["product_id"],"acquisition_utc":None},
        release_manifest=dict(path=str(MANIFEST),sha256=sha(MANIFEST)),
        dora_commit=revision,perception_sha256=sha(PERC),analysis_sha256=sha(DORA/"dora/tools/analysis.py"))
    inputs,clouds=get_sources(manifest)
    constants=fixed_constants()
    factors=np.asarray(constants["band_mean"],dtype=np.float64)
    os.environ.update(CUDA_VISIBLE_DEVICES="-1",DORA_DATA=str(BASE),OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",
        HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",NO_ALBUMENTATIONS_UPDATE="1",DO_NOT_TRACK="1")
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(DORA))
    sys.argv=[__file__,"--temp_dir",str(NATIVE)]
    from dora.tools import analysis, perception
    import torch
    torch.set_num_threads(1)
    if perception.DEVICE.type!="cpu" or torch.cuda.is_available() or Path(perception.__file__).resolve()!=PERC:
        raise RuntimeError("Expected fixed CPU-only DORA")
    if resume:
        numbers=read(OUT/"scale_pending.json")
        prior_manifest=read(OUT/"input_manifest.json")
        if numbers["constants"]!=constants or not numbers["positive_control_pass"] or prior_manifest["weight"]!=manifest["weight"]:
            raise ValueError("Resume inputs differ from the frozen pending run")
        for key in ("dora_commit","perception_sha256","analysis_sha256","release_manifest","aoi","shuicheng","prior_evidence"):
            if prior_manifest[key]!=manifest[key]:
                raise ValueError("Resume source mismatch: "+key)
        for rec in numbers["positive_controls"].values():
            identity(rec["input_path"],rec["input_sha256"])
            identity(rec["mask_path"],rec["mask_sha256"])
        for item in prior_manifest["reference_files"]:
            identity(item["path"],item["sha256"])
        if [numbers["scale"][s]["needs_alignment"] for s in PHASES]!=[False,True]:
            raise ValueError("Unexpected mixed branch")
        numbers["mixed_branch_decision"]=dict(actor="用户",quote="复用 N15 灾前掩膜，仅重跑灾后（建议）",
            dialogue_utc="2026-12-02T03:59:50.923Z",source="N15b 对话的选项答复",
            before_new_shuicheng_inference=True,pending_receipt_sha256=sha(OUT/"scale_pending.json"))
        load_sc={s:sc_arrays(inputs[s],clouds[s]) for s in PHASES}
        numbers["resumed_utc"]=datetime.now(timezone.utc).isoformat()
        finish(numbers,inputs,load_sc,factors,perception,prior_manifest)
        return
    data={}
    controls={}
    release=read(MANIFEST)["files"]
    for name in REGIONS:
        path,a,valid,desc=reference(name,refdir,release,analysis.ras_concat,manifest)
        data[name]=(a,valid)
        rec=infer(name,path,perception.seg_landslide_ms,valid.all(axis=0))
        controls[name]=dict(**desc,**rec)
    dump("input_manifest.json",manifest)
    control_pass=any(row["positive_fraction"]>=0.01 for row in controls.values())
    numbers=dict(started_utc=datetime.fromtimestamp(time.time()-(time.perf_counter()-start),timezone.utc).isoformat(),
        device="cpu",cuda_visible_devices="-1",torch_threads=torch.get_num_threads(),gpu_peak_bytes=None,
        protocol="按 N15b 冻结协议执行",positive_controls=controls,positive_control_pass=control_pass,
        reference_point_lon_lat=[104.670,26.261],published_area_m2=320000,circle_radius_m=150,constants=constants)
    if not control_pass:
        numbers.update(outcome="调用链或权重存在问题",video_eligible=False,refit_performed=False,
            elapsed_s=time.perf_counter()-start,finished_utc=datetime.now(timezone.utc).isoformat())
        dump("numbers.json",numbers)
        return
    references=[]
    for i in range(14):
        raw=np.concatenate([a[i][m[i]].astype(np.float64) for a,m in data.values()])
        references.append(dict(**stats(raw/factors[i]),raw_pooled_median=float(np.median(raw))))
    terrain=references[12:14]
    physical=(0<=terrain[0]["raw_pooled_median"]<=60 and 0<=terrain[1]["raw_pooled_median"]<=5000)
    numbers.update(terrain_reference=dict(slope_median=terrain[0]["raw_pooled_median"],elevation_median=terrain[1]["raw_pooled_median"],
        within_protocol_physical_ranges=physical,by_region={n:[float(np.median(a[i][m[i]])) for i in (12,13)] for n,(a,m) in data.items()}),
        reference_statistics="Pooled population (pixel-weighted), raster band mask and finite values, ddof=0.",
        shuicheng_statistics="Per band, unmasked finite pixels outside product GML polygons (cell centers).",
        band_statistics=[dict(band=b,band_mean=float(factors[i]),reference=references[i]) for i,b in enumerate(BANDS)],
        scale={},before={},after={},calls={},alignment_inputs={})
    old=read(PRIOR/"numbers.json")
    load_sc={}
    for side in PHASES:
        a,valid,cl=sc_arrays(inputs[side],clouds[side])
        load_sc[side]=(a,valid,cl)
        overs=[]
        for i,row in enumerate(numbers["band_statistics"]):
            x=a[i][valid[i] & ~cl].astype(np.float64)/factors[i]
            stat=stats(x)
            delta=abs(stat["mean"]-references[i]["mean"])
            over=delta>references[i]["std"]
            overs.append(over)
            row[side]=dict(**stat,abs_difference=delta,above_ref_sigma=over)
        count=sum(overs[:12])
        numbers["scale"][side]=dict(spectral_bands_over=count,needs_alignment=count>=8)
        beforemask=PRIOR/f"{side}_mask.tif"
        identity(beforemask,old["periods"][side]["mask_sha256"])
        numbers["before"][side]=assess(side,inputs[side],beforemask,cl)
    needed=[numbers["scale"][s]["needs_alignment"] for s in PHASES]
    if len(set(needed))!=1:
        dump("scale_pending.json",numbers)
        raise ValueError("Mixed per-date scale decisions; research authority needed")
    finish(numbers,inputs,load_sc,factors,perception,manifest)


def finish(numbers,inputs,load_sc,factors,perception,manifest):
    needed=[numbers["scale"][s]["needs_alignment"] for s in PHASES]
    physical=numbers["terrain_reference"]["within_protocol_physical_ranges"]
    if any(needed):
        for side in PHASES:
            a,valid,cl=load_sc[side]
            if not numbers["scale"][side]["needs_alignment"]:
                rec=numbers["before"][side]
                previous=Path(rec["mask_path"])
                identity(previous,rec["mask_sha256"])
                copy=OUT/f"{side}_mask.tif"
                shutil.copyfile(previous,copy)
                identity(copy,rec["mask_sha256"])
                numbers["after"][side]=dict(**assess(side,inputs[side],copy,cl),
                    provenance="N15 mask reused byte-for-byte, no new call",source_mask=str(previous))
                continue
            result=a.astype(np.float32,copy=True)
            for i,row in enumerate(numbers["band_statistics"][:12 if physical else 14]):
                s=row[side]
                ref=row["reference"]
                if s["std"]==0:
                    raise ValueError("Undefined affine mapping for zero image sigma")
                x=a[i].astype(np.float64)/factors[i]
                result[i]=((x-s["mean"])/s["std"]*ref["std"]+ref["mean"])*factors[i]
            path=WORK/f"{side}_aligned_14b.tif"
            with rasterio.open(inputs[side]) as base, rasterio.open(path,"w",**base.profile) as target:
                target.write(result)
                target.descriptions=base.descriptions
            if not np.array_equal(imread(path),np.moveaxis(result,0,-1),equal_nan=True):
                raise ValueError("Fixed reader disagrees with aligned values")
            observed=[]
            for i in range(14):
                observed.append(stats(result[i][valid[i] & ~cl].astype(np.float64)/factors[i]))
            numbers["alignment_inputs"][side]=dict(path=str(path),sha256=sha(path),post_write_stats=observed,
                terrain_unchanged=bool(np.array_equal(a[-2:],result[-2:])),transformed_bands=12 if physical else 14)
            call=infer(side,path,perception.seg_landslide_ms,valid.all(axis=0))
            numbers["calls"][side]=call
            numbers["after"][side]=assess(side,path,Path(call["mask_path"]),cl)
        use=numbers["after"]
    else:
        use=numbers["before"]
    numerator=use["pre"]["within_150m_center_area_m2"]
    denominator=use["post"]["within_150m_center_area_m2"]
    ratio=numerator/denominator if denominator else None
    near=use["post"]["nearest_positive_footprint_distance_m"]
    gates=dict(positive_control=numbers["positive_control_pass"],location_le_150m=near is not None and near<=150,
               pre_circle_area_lt_20pct_post=ratio is not None and ratio<.20)
    end=datetime.now(timezone.utc)
    numbers.update(refit_performed=any(needed),gates=gates,pre_to_post_circle_ratio=ratio,
        video_eligible=all(gates.values()),outcome="可进视频" if all(gates.values()) else "未达可进视频门槛",
        elapsed_s=(end-datetime.fromisoformat(numbers["started_utc"])).total_seconds(),
        elapsed_scope="wall clock including user decision and orchestration; direct invocation times are separate",
        total_model_call_s=sum(c["elapsed_s"] for c in [*numbers["positive_controls"].values(),*numbers["calls"].values()]),
        finished_utc=end.isoformat(), dates_utc={s:manifest["shuicheng"][s]["acquisition_utc"] for s in PHASES},
        metric_definition="Positive footprint uses the nearest point on a positive 10 m cell. Circle and cloud membership use pixel centers.",
        input_manifest=str(OUT/"input_manifest.json"),input_manifest_sha256=sha(OUT/"input_manifest.json"))
    dump("numbers.json",numbers)


if __name__=="__main__":
    run(Path(sys.argv[1]).resolve(),resume=sys.argv[2:]==["resume-post"])
