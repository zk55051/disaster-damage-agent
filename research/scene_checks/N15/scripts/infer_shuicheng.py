"""Direct calls to pinned DORA. No reference geometry, annotations or benchmark inputs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone

N15 = Path(__file__).resolve().parents[1]
ROOT = Path("D:/dda/n15")
PIN = "0463254facde24302fa4fef360975f6d1f195eee"
SRC = N15.parents[1] / "disaster-damage-agent" / "third_party" / "DORA"
MASKS = N15 / "B"
EXPECTED = {"pre":"4fe5402ce8275a9ba4d5da6f0d77a654e0d5c0f3ebf0539816f0f7ffa07391ab",
            "post":"cd0ef15c3b4946f936422be3ef1831622bfec9038d448bd9aa1038d08a05c90b"}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_n14():
    code = """$ErrorActionPreference='Stop'
$active=@(Get-CimInstance Win32_Process | Where-Object {
  $_.Name -in 'python.exe','pythonw.exe','uvicorn.exe' -and
  $_.CommandLine -match 'dora\.tools\.perception|ddagent.+gateway|uvicorn.+ddagent'
})
Write-Output $active.Count"""
    result = subprocess.run(["powershell.exe","-NoProfile","-Command",code],check=True,capture_output=True,timeout=18)
    listening = False
    try:
        with socket.create_connection(("127.0.0.1",8080),timeout=0.7):
            listening = True
    except ConnectionRefusedError:
        pass
    active = int(result.stdout.strip())
    if active or listening:
        raise RuntimeError(f"N14 active: services={active}, gateway_port={listening}. GPU deferred.")
    return {"checked_utc":datetime.now(timezone.utc).isoformat(),"conflicting_processes":active,"gateway_8080":listening}


def run():
    device = sys.argv[1]
    if device not in ("gpu","cpu"):
        raise ValueError("Expected gpu or cpu")
    revision = subprocess.check_output(["git","-C",str(SRC),"rev-parse","HEAD"],text=True).strip()
    if revision != PIN:
        raise ValueError("DORA commit changed")
    if device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    else:
        check_n14()
    os.environ.update(DORA_DATA=str(ROOT), PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1",
                      NO_ALBUMENTATIONS_UPDATE="1", HF_HUB_DISABLE_TELEMETRY="1")
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(SRC))
    sys.argv = [__file__, "--temp_dir",str(ROOT/"out"/"shuicheng")]
    from dora.tools import perception
    import torch
    import rasterio
    import numpy as np
    if Path(perception.__file__).resolve() != SRC/"dora"/"tools"/"perception.py":
        raise ValueError("Incorrect DORA import")
    if (perception.DEVICE.type=="cuda") != (device=="gpu"):
        raise ValueError("Device mismatch")
    times = {"commit":PIN,"device":str(perception.DEVICE),"phases":{}}
    fn = perception.seg_landslide_ms
    if not callable(fn):
        fn = fn.fn
    for phase in ("post","pre"):
        path = ROOT/"work"/"shuicheng"/f"{phase}_14b.tif"
        if sha(path)!=EXPECTED[phase]:
            raise ValueError("Input hash mismatch")
        guard = check_n14() if device=="gpu" else {"cuda_hidden":True}
        if device=="gpu":
            torch.cuda.reset_peak_memory_stats()
        start=time.perf_counter()
        result=json.loads(fn(str(path)))
        elapsed=time.perf_counter()-start
        if result.get("tool")!="seg.landslide_ms" or "error" in result or result.get("status")=="stub":
            raise RuntimeError(str(result.get("error","DORA returned an invalid result")))
        mask=Path(result["mask_path"]).resolve()
        if not mask.is_relative_to(ROOT/"out"/"shuicheng"):
            raise ValueError("Unexpected output location")
        with rasterio.open(path) as src, rasterio.open(mask) as pred:
            if (src.shape,src.crs,src.transform)!=(pred.shape,pred.crs,pred.transform) or not np.isin(pred.read(1),[0,255]).all():
                raise ValueError("Native mask failed grid/class check")
        saved=MASKS/f"{phase}_mask.tif"
        shutil.copyfile(mask,saved)
        times["phases"][phase]={"input_sha256":sha(path),"mask_sha256":sha(saved),"mask":str(saved),
                               "elapsed_s":elapsed,"forward_ms":result["_meta"]["forward_ms"],
                               "torch_peak_allocated_bytes":torch.cuda.max_memory_allocated() if device=="gpu" else None,
                               "torch_peak_reserved_bytes":torch.cuda.max_memory_reserved() if device=="gpu" else None,
                               "exclusivity":guard}
        (MASKS/"inference.json").write_text(json.dumps(times,indent=2)+"\n",encoding="utf-8",newline="\n")
        print(phase, elapsed, flush=True)


if __name__ == "__main__":
    run()
