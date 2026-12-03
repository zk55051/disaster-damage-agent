"""Whole-site bitemporal DORA inference, with full-coverage 2048 blocks when authorized."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Timer

import numpy as np
import psutil
import rasterio as rio
from rasterio.windows import Window

from gvlm_prepare import EVIDENCE, SITES, WORK, digest
from infer_shuicheng import PIN, ROOT, SRC

ICT = "D:/anaconda3/envs/ict/python.exe"
OUT = ROOT/"out"/"gvlm"


def wait_for_n14():
    """Read-only GPU exclusion check. Never terminate the other task."""
    previous=None
    # Inspect the OS TCP listening table directly; a short Windows connect
    # timeout alone cannot distinguish an inactive listener from an obscured one.
    code="""$ErrorActionPreference='Stop'
$services=@(Get-CimInstance Win32_Process | Where-Object {
 $_.Name -in 'python.exe','pythonw.exe','uvicorn.exe' -and
 $_.CommandLine -match 'dora\\.tools\\.perception|ddagent.+gateway|uvicorn.+ddagent'
})
$listeners=@([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
 Where-Object {$_.Port -eq 8080})
Write-Output ("{0},{1}" -f $services.Count,$listeners.Count)"""
    while True:
        try:
            snap=subprocess.run(["powershell.exe","-NoProfile","-Command",code],timeout=25,
                                capture_output=True,check=True,text=True)
            services,listeners=map(int,snap.stdout.strip().split(","))
        except (subprocess.SubprocessError,ValueError,OSError):
            reason="n14_visibility_unavailable"
        else:
            if services==0 and listeners==0:
                return {"checked_utc":datetime.now(UTC).isoformat(),"conflicting_processes":0,
                        "gateway_8080":False,"method":"CIM and OS TCP LISTEN table"}
            reason="gateway_or_perception_active"
        if previous!=reason:
            print("GPU deferred",reason,datetime.now(UTC).isoformat(),flush=True)
            previous=reason
        Event().wait(45)


def save(path, value):
    tmp=path.with_suffix(path.suffix+".part")
    tmp.write_text(json.dumps(value,indent=2)+"\n",encoding="utf-8",newline="\n")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text("utf-8"))


def layout(w,h,tiled):
    if not tiled:
        yield Window(0,0,w,h)
        return
    for r in range(0,h,2048):
        for c in range(0,w,2048):
            yield Window(c,r,min(2048,w-c),min(2048,h-r))


def input_tile(source, win, dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    with rio.open(source) as ds, rio.open(dest,"w",driver="GTiff",height=int(win.height),
            width=int(win.width),transform=ds.window_transform(win),crs=ds.crs,
            count=3,dtype="uint8",interleave="pixel",photometric="RGB") as out:
        out.write(ds.read(window=win))


def verify_mask(ds,grid,win):
    if (ds.width!=win.width or ds.height!=win.height or ds.crs!=grid.crs or ds.count!=1
            or not ds.transform.almost_equals(grid.window_transform(win),precision=1e-10)):
        raise ValueError("Prediction grid mismatch")


def call_site_tool(fn,paths,strategy,job,identity):
    started=time.perf_counter()
    def timed_out():
        save(job/"whole_timeout.json",{"identity":identity,"scope":"direct seg.landslide_bitemporal only",
             "limit_s":1800,"elapsed_direct_s":time.perf_counter()-started,
             "timed_out_utc":datetime.now(UTC).isoformat()})
        os._exit(124)  # This dedicated worker owns only the current DORA call.
    timer=Timer(1800,timed_out) if strategy=="whole" else None
    if timer:
        timer.daemon=True
        timer.start()
    try:
        response=fn(*paths)
        elapsed=time.perf_counter()-started
    finally:
        if timer:
            timer.cancel()
    if strategy=="whole" and elapsed>1800:
        timed_out()
    return json.loads(response),elapsed


def worker(site,mode,strategy,identity):
    case=EVIDENCE/site/mode
    job=OUT/site/mode/strategy
    job.mkdir(parents=True,exist_ok=True)
    wait_for_n14()
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(SRC))
    sys.argv=[__file__,"--temp_dir",str(job/"dora")]
    from dora.tools import perception
    import torch
    if perception.DEVICE.type!="cuda" or Path(perception.__file__).resolve()!=SRC/"dora/tools/perception.py":
        raise RuntimeError("Fixed DORA checkout and CUDA are required")
    fn=perception.seg_landslide_bitemporal
    if not callable(fn):
        fn=fn.fn
    pair=read(EVIDENCE/"input_manifest.json")["sites"][site]["grids"][mode]
    tile_times=[]
    with rio.open(pair[0]) as grid:
        for win in layout(grid.width,grid.height,strategy=="tiles"):
            key=f"r{win.row_off}_c{win.col_off}"
            record=job/(key+".json")
            if record.exists():
                prev=read(record)
                if (prev["identity"]==identity and prev.get("window")==list(win.flatten()) and Path(prev["mask"]).is_file()
                        and digest(Path(prev["mask"]))==prev["mask_sha256"]):
                    tile_times.append(prev)
                    continue
                raise ValueError("Stale checkpoint in D inference")
            if strategy=="tiles":
                paths=[]
                for idx,source in enumerate(pair,1):
                    path=WORK/site/mode/"tiles"/key/f"img{idx}_HR.tif"
                    input_tile(source,win,path)
                    paths.append(str(path))
            else:
                paths=pair
            guard=wait_for_n14()
            torch.cuda.reset_peak_memory_stats()
            result,seconds=call_site_tool(fn,paths,strategy,job,identity)
            if result.get("tool")!="seg.landslide_bitemporal" or result.get("status")=="stub" or "error" in result:
                raise RuntimeError(str(result.get("error","Unexpected DORA response")))
            output=Path(result["mask_path"]).resolve()
            if not output.is_relative_to((job/"dora").resolve()):
                raise ValueError("Unexpected DORA output path")
            dest=job/(key+".tif")
            with rio.open(output) as ds:
                verify_mask(ds,grid,win)
            shutil.copyfile(output,dest)
            proof={"identity":identity,"mask":str(dest),"mask_sha256":digest(dest),"window":win.flatten(),
                   "direct_call_elapsed_s":seconds,"forward_ms":result["_meta"]["forward_ms"],
                   "torch_peak_allocated_bytes":torch.cuda.max_memory_allocated(),
                   "torch_peak_reserved_bytes":torch.cuda.max_memory_reserved(),"n14_check":guard}
            save(record,proof)
            tile_times.append(proof)
            print(site,mode,key,round(seconds,2),flush=True)
        pred=OUT/site/mode/"landslide_mask.tif"
        partial=pred.with_suffix(".tif.part")
        n=0
        with rio.open(partial,"w",driver="GTiff",count=1,dtype="uint8",width=grid.width,height=grid.height,
                crs=grid.crs,transform=grid.transform,tiled=True,compress="deflate",BIGTIFF="IF_SAFER") as dst:
            for row in tile_times:
                win=Window(*row["window"])
                with rio.open(row["mask"]) as ds:
                    verify_mask(ds,grid,win)
                    for _,sub in ds.block_windows(1):
                        pix=ds.read(1,window=sub)
                        if not np.isin(pix,[0,255]).all():
                            raise ValueError("DORA mask has unexpected classes")
                        dst.write(pix,1,window=Window(win.col_off+sub.col_off,win.row_off+sub.row_off,sub.width,sub.height))
                n+=int(win.width*win.height)
        if n!=grid.width*grid.height:
            raise ValueError("Incomplete station")
        partial.replace(pred)
    save(case/"inference.json",{"status":"complete","site":site,"mode":mode,"strategy":strategy,
        "identity":identity,"mask_path":str(pred),"mask_sha256":digest(pred),"full_pixels":n,
        "input_paths":pair,"blocks":len(tile_times),"block_receipts":str(job),
        "accumulated_direct_call_s":sum(row["direct_call_elapsed_s"] for row in tile_times),
        "peak_torch_allocated_bytes":max(row["torch_peak_allocated_bytes"] for row in tile_times),
        "peak_torch_reserved_bytes":max(row["torch_peak_reserved_bytes"] for row in tile_times),
        "completed_utc":datetime.now(UTC).isoformat()})


def supervisor(site,mode):
    case=EVIDENCE/site/mode
    case.mkdir(parents=True,exist_ok=True)
    data=read(EVIDENCE/"input_manifest.json")["sites"][site]
    if not data["overlap"]["all_17_excluded"]:
        raise ValueError("Site overlap unresolved")
    rev=subprocess.check_output(["git","-C",str(SRC),"rev-parse","HEAD"],text=True).strip()
    if rev!=PIN:
        raise ValueError("DORA checkout changed")
    pair=data["grids"][mode]
    with rio.open(pair[0]) as ds:
        pixels=ds.width*ds.height
    free=psutil.virtual_memory().available
    # Fixed helper simultaneously holds 6 uint8 channels and 6 float32 after normalization.
    # Add 1 GiB for model/interpreter/GDAL; this is a planning estimate, not measured peak.
    estimate=pixels*30+2**30
    strategy="tiles" if estimate>free else "whole"
    sha=[digest(Path(i)) for i in pair]
    verified=read(EVIDENCE/"grid_verification.json")["grids"][site][mode]
    if [(str(Path(p)),s) for p,s in zip(pair,sha)]!=[(row["path"],row["sha256"]) for row in verified]:
        raise ValueError("DORA inputs differ from the verified paired grid")
    weights=ROOT/"checkpoints"/"seg_landslide_bitemporal.safetensors"
    actual_weight_sha=digest(weights)
    receipt=read(EVIDENCE.parent/"weight_receipt.json")
    verified_weights=[r for r in receipt["files"] if r["product_id"]=="checkpoints/"+weights.name]
    if (len(verified_weights)!=1 or verified_weights[0]["sha256"]!=actual_weight_sha
            or verified_weights[0]["matches_release_manifest"] is not True):
        raise ValueError("DORA weights differ from the verified archive receipt")
    identity=":".join([rev,actual_weight_sha,*sha])
    if (case/"inference.json").exists():
        prev=read(case/"inference.json")
        if prev["status"]=="complete" and prev["identity"]==identity and digest(Path(prev["mask_path"]))==prev["mask_sha256"]:
            return
        raise ValueError("Stale complete inference receipt")
    decision={"utc":datetime.now(UTC).isoformat(),"pixels":pixels,"available_host_bytes":free,
        "estimated_host_bytes":estimate,"estimate_basis":"30 B/pixel + 1 GiB runtime/model allowance",
        "early_tiling_authorized":True,"strategy":strategy,"identity":identity,
        "edge_effect":"Each full-coverage 2048 block resets DORA's internal 518-pixel grid." if strategy=="tiles" else None}
    save(case/"execution_decision.json",decision)
    tmp=WORK/"tmp"
    tmp.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,DORA_DATA=str(ROOT),NO_ALBUMENTATIONS_UPDATE="1",HF_HUB_OFFLINE="1",
             HF_HUB_DISABLE_TELEMETRY="1",PYTHONDONTWRITEBYTECODE="1",TEMP=str(tmp),TMP=str(tmp))
    while True:
        wait_for_n14()
        proc=subprocess.run([ICT,__file__,site,mode,"--worker",strategy,"--identity",identity],env=env)
        if proc.returncode==0:
            return
        if proc.returncode!=124 or strategy!="whole":
            proc.check_returncode()
        timeout_proof=read(OUT/site/mode/"whole"/"whole_timeout.json")
        if timeout_proof["identity"]!=identity or timeout_proof["elapsed_direct_s"]<1800:
            raise ValueError("Cannot attribute whole-site timeout to this DORA input")
        decision["direct_call_timeout"]=timeout_proof
        strategy="tiles"
        decision["strategy"]=strategy
        decision["edge_effect"]="Each full-coverage 2048 block resets DORA's internal 518-pixel grid."
        save(case/"execution_decision.json",decision)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("site",choices=SITES)
    ap.add_argument("mode",choices=("native","main_059"))
    ap.add_argument("--worker",choices=("whole","tiles"))
    ap.add_argument("--identity")
    args=ap.parse_args()
    if args.worker:
        worker(args.site,args.mode,args.worker,args.identity)
    else:
        supervisor(args.site,args.mode)
