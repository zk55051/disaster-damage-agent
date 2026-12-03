"""Fetch only source COG blocks used by the frozen Huarong AOI; strip SAS from all evidence."""
from concurrent.futures import ThreadPoolExecutor
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import re
from threading import Lock
from urllib.parse import urlsplit

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import from_bounds, Window
import requests
from tifffile import TiffFile

from c_catalog import OUT, dump, frozen

DATA=Path("D:/dda/n15/n15b")
RAW=DATA/"raw"/"huarong"
WORK=DATA/"work"/"huarong"
S=262144

def sha(bb):
    return hashlib.sha256(bb).hexdigest()

class SafeRequestError(Exception):
    pass

def fetch(url, headers=None, limit=300000, allowed_status=(200,)):
    try:
        with requests.get(url,headers=headers,timeout=(15,45),stream=True) as resp:
            if resp.status_code not in allowed_status:
                raise SafeRequestError(f"GET {urlsplit(url).hostname}: HTTP {resp.status_code}")
            data=resp.raw.read(limit+1,decode_content=True)
            if len(data)>limit:
                raise SafeRequestError("unexpected transfer size; refused whole-object read")
            return data,resp.headers
    except requests.RequestException as exc:
        raise SafeRequestError("GET "+str(urlsplit(url).hostname)+": "+type(exc).__name__) from None

class Blocks:
    def __init__(self,key,asset,ident,timestamp):
        self.root=RAW/key
        self.root.mkdir(parents=True,exist_ok=True)
        self.url=asset
        self.ident=ident
        self.timestamp=timestamp
        self.path=OUT/f"{key}_ranges.json"
        self.entries=json.loads(self.path.read_bytes()) if self.path.exists() else {}
        self.lock=Lock()
        self.length=None
        self.signed=self.url
        if "blob.core.windows.net" in self.url:
            u=urlsplit(self.url)
            account=u.hostname.split(".")[0]
            container=u.path.split("/")[1]
            api="https://planetarycomputer.microsoft.com/api/sas/v1/token/"+account+"/"+container
            raw,_=fetch(api)
            self.signed=self.url+"?"+json.loads(raw)["token"]
        self.block(0)

    def block(self,i):
        start=i*S
        end=min(start+S-1,self.length-1) if self.length else start+S-1
        file=self.root/f"{start}.bin"
        row=self.entries.get(str(start))
        if row and row["source"]==self.url and file.is_file():
            content=file.read_bytes()
            if len(content)==row["bytes"] and sha(content)==row["sha256"]:
                self.length=row["object_length"]
                return content
        data,h=fetch(self.signed,{"Range":f"bytes={start}-{end}","Accept-Encoding":"identity"},limit=S,allowed_status=(206,))
        match=re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",h.get("Content-Range",""))
        if not match or int(match[1])!=start:
            raise SafeRequestError(f"range {start} mismatch from {urlsplit(self.url).hostname}")
        stop,total=int(match[2]),int(match[3])
        if stop!=min(start+S-1,total-1) or len(data)!=stop-start+1:
            raise SafeRequestError("Content-Range end or payload length mismatch")
        with self.lock:
            if self.length is not None and total!=self.length:
                raise SafeRequestError("source size changed")
            self.length=total
            file.write_bytes(data)
            self.entries[str(start)]=dict(product_id=self.ident,source=self.url,acquired_utc=self.timestamp,
                bytes=len(data),sha256=sha(data),object_length=total,range_inclusive=[start,stop],path=str(file),
                downloaded_utc=datetime.now(timezone.utc).isoformat())
            dump(self.path,self.entries)
        return data

class Reader(io.RawIOBase):
    def __init__(self,b): self.b,self.pos=b,0
    def tell(self): return self.pos
    def seekable(self): return True
    def readable(self): return True
    def seek(self,offset,whence=0):
        self.pos=[0,self.pos,self.b.length][whence]+offset
        if self.pos<0: raise ValueError("negative seek")
        return self.pos
    def read(self,n=-1):
        if n<0 or n is None or n>15_000_000: raise ValueError("refused bulk read")
        stop=min(self.pos+n,self.b.length)
        out=[]
        while self.pos<stop:
            i,j=divmod(self.pos,S)
            bb=self.b.block(i)
            k=min(stop-self.pos,len(bb)-j)
            out.append(bb[j:j+k])
            self.pos+=k
        return b"".join(out)
    def readinto(self,buf):
        v=self.read(len(buf))
        buf[:len(v)]=v
        return len(v)

def prepare(key,asset,ident,timestamp,scene):
    cache=Blocks(key,asset,ident,timestamp)
    def opener(path,mode="rb"):
        if Path(path).name==key+".tif" and mode.startswith("r"):
            return Reader(cache)
        raise FileNotFoundError(path)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",GDAL_PAM_ENABLED="NO"):
        with rasterio.open(key+".tif",driver="GTiff",opener=opener) as ds:
            bounds=transform_bounds(scene["projected_crs"],ds.crs,*scene["bbox_projected_xyxy_m"])
            w=from_bounds(*bounds,ds.transform)
            left,top=math.floor(w.col_off)-4,math.floor(w.row_off)-4
            right,bottom=math.ceil(w.col_off+w.width)+4,math.ceil(w.row_off+w.height)+4
            win=Window(left,top,right-left,bottom-top).intersection(Window(0,0,ds.width,ds.height))
            with TiffFile(Reader(cache)) as tf:
                page=tf.pages[0]
                if not page.is_tiled: raise ValueError("not a tiled COG")
                ncol=math.ceil(ds.width/page.tilewidth)
                blocks=set()
                for r in range(int(win.row_off)//page.tilelength,math.ceil((win.row_off+win.height)/page.tilelength)):
                    for c in range(int(win.col_off)//page.tilewidth,math.ceil((win.col_off+win.width)/page.tilewidth)):
                        j=r*ncol+c
                        offset,length=page.dataoffsets[j],page.databytecounts[j]
                        blocks.update(range(offset//S,(offset+length-1)//S+1))
                planned=len(blocks|set(int(k)//S for k in cache.entries))*S
                if planned>500_000_000: raise ValueError("unexpected source-window estimate; inspect total budget")
                with ThreadPoolExecutor(6) as pool:
                    for _ in pool.map(cache.block,sorted(blocks)): pass
            raw=ds.read(1,window=win,masked=True).astype(np.float32).filled(np.nan)
            affine=ds.window_transform(win)
            srccrs=ds.crs.to_string()
            src=dict(crs=srccrs,shape=[ds.height,ds.width],source_pixel_size=list(ds.res),nodata=ds.nodata,
                     mask_flags=[str(x.name) for x in ds.mask_flag_enums[0]],descriptions=list(ds.descriptions),
                     units=list(ds.units),scale=list(ds.scales),offset=list(ds.offsets),source_window=list(win.flatten()),
                     asset=asset,product_id=ident,acquisition_utc=timestamp,native_valid=int(np.isfinite(raw).sum()))
            if any(v!=1 for v in ds.scales) or any(v!=0 for v in ds.offsets): raise ValueError("encoded scale requires interpretation")
    out=np.full((scene["grid_height_px"],scene["grid_width_px"]),np.nan,dtype="float32")
    grid=rasterio.Affine.from_gdal(*scene["gdal_geotransform"])
    method=Resampling.bilinear if key=="dem" else Resampling.nearest
    reproject(raw,out,src_transform=affine,src_crs=srccrs,src_nodata=np.nan,
              dst_transform=grid,dst_crs=scene["projected_crs"],dst_nodata=np.nan,resampling=method,num_threads=1)
    path=WORK/f"{key}.tif"
    with rasterio.open(path,"w",driver="GTiff",width=out.shape[1],height=out.shape[0],count=1,dtype="float32",transform=grid,
                       crs=scene["projected_crs"],nodata=np.nan,compress="deflate") as ds:
        ds.write(out,1)
    src.update(local_grid_path=str(path),grid_sha256=sha(path.read_bytes()),grid_bytes=path.stat().st_size,valid=int(np.isfinite(out).sum()),
               valid_positive=int(np.sum(np.isfinite(out)&(out>0))),resampling=method.name,grid_range=[float(np.nanmin(out)),float(np.nanmax(out))],
               saved_source_bytes=sum(r["bytes"] for r in cache.entries.values()),source_range_manifest=cache.path.name)
    dump(OUT/f"{key}_input.json",src)
    print(key,src["saved_source_bytes"],src["valid"],src["grid_range"],flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("keys",nargs="*")
    args=p.parse_args()
    scene=frozen("huarong")
    pair=json.loads((OUT/"pairing.json").read_bytes())["huarong"]
    files={}
    for phase in ("pre","post"):
        r=pair[phase]
        files[phase+"_power"]=(r["vv"],r["id"],r["start_utc"])
    dem="Copernicus_DSM_COG_10_N29_00_E112_00_DEM"
    wc="ESA_WorldCover_10m_2021_v200_N27E111_Map"
    files["dem"]=(f"https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com/{dem}/{dem}.tif",dem,None)
    files["worldcover"]=(f"https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/{wc}.tif",wc,None)
    WORK.mkdir(parents=True,exist_ok=True)
    for key in args.keys or files:
        evidence=OUT/f"{key}_input.json"
        if evidence.exists():
            prior=json.loads(evidence.read_bytes())
            if sha(Path(prior["local_grid_path"]).read_bytes())==prior["grid_sha256"]:
                continue
        prepare(key,*files[key],scene)

if __name__=="__main__":
    main()
