"""Publication-sized figures from verified, saved input and mask pairs; no model calls."""
import json
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image, ImageDraw, ImageFont
from pyproj import Geod

from landslide_run import OUT, PRIOR, PREP, REGIONS, read, sha, dump

PAPER="#f7f6f1"
INK="#193436"
MUTED="#465e5e"
RED=(251,99,59)
MINT="#3be5dc"
FONTS=Path("C:/Windows/Fonts")
GEO=Geod(ellps="WGS84")


def label(d,xy,s,size,color=INK,bold=False):
    font=ImageFont.truetype(str(FONTS/("msyhbd.ttc" if bold else "msyh.ttc")),size)
    d.text(xy,s,fill=color,font=font)


def stroke(d,x1,y,x2,color="#a0adab",width=2):
    d.line((x1,y,x2,y),fill=color,width=width)


def canvas(title,sub):
    img=Image.new("RGB",(1920,1080),PAPER)
    d=ImageDraw.Draw(img)
    label(d,(53,30),title,45,bold=True)
    label(d,(54,101),sub,23,MUTED)
    stroke(d,53,151,1867)
    return img,d


def rgb_input(path):
    with rasterio.open(path) as d:
        return np.moveaxis(d.read([4,3,2]),0,-1)


def stretch(inputs):
    a=np.concatenate([r.reshape(-1,3) for r in inputs])
    low,high=np.percentile(a,[1,98.5],axis=0)
    return [Image.fromarray(np.rint(255*np.clip((r-low)/np.maximum(high-low,1),0,1)**.82).astype("uint8")) for r in inputs]


def with_mask(rgb,pred):
    with rasterio.open(pred) as d:
        m=d.read(1)==255
    if m.shape!=(rgb.height,rgb.width):
        raise ValueError("Display grid mismatch")
    x=np.asarray(rgb,dtype=float).copy()
    x[m]=.32*x[m]+.68*np.array(RED)
    return Image.fromarray(np.rint(x).astype("uint8"))


def scale(d,x,y,length,label_text):
    span=round(length)
    d.rounded_rectangle((x-8,y-33,x+max(77,span+8),y+9),radius=4,fill="#152c30")
    label(d,(x,y-34),label_text,18,"white",True)
    d.line((x,y,x+span,y),fill="white",width=3)
    for t in (x,x+span):
        d.line((t,y-4,t,y+2),fill="white",width=2)


def references(numbers):
    files=[]
    for idx,name in enumerate(REGIONS,1):
        rec=numbers["positive_controls"][name]
        path=Path(rec["input_path"])
        if sha(path)!=rec["input_sha256"] or sha(rec["mask_path"])!=rec["mask_sha256"]:
            raise ValueError("Reference changed")
        rgb=stretch([rgb_input(path)])[0]
        overlay=with_mask(rgb,rec["mask_path"])
        img,d=canvas(f"日本参考区 {idx}  ·  固定模型正对照",
            f"{name}    /    Landslide4Sense    /    DORA v1.1   ·   seg.landslide_ms")
        with rasterio.open(path) as ds:
            t=ds.transform
            if ds.crs.to_epsg()!=4326 or t.b or t.d:
                raise ValueError("Geographic bar expects rectilinear WGS84 Japan input")
        clon,clat=t*(rgb.width/2,rgb.height/2)
        dx=GEO.inv(clon,clat,clon+t.a,clat)[2]
        dy=GEO.inv(clon,clat,clon,clat+t.e)[2]
        h=687
        w=round(h*rgb.width*dx/(rgb.height*dy))
        for panel_left,title,pic in [(169,"多光谱真彩色",rgb),(1062,"滑坡预测叠加",overlay)]:
            left=panel_left+(687-w)//2
            label(d,(left,164),title,29,bold=True)
            top=219
            img.paste(pic.resize((w,h),Image.Resampling.NEAREST),(left,top))
            lon,lat=t*(21/w*rgb.width,(h-20)/h*rgb.height)
            mx=GEO.inv(lon,lat,lon+t.a,lat)[2]
            scale(d,left+21,top+h-20,500/mx*w/rgb.width,"500 m")
        d.rectangle((53,936,80,958),fill=RED)
        label(d,(94,923),f"预测为滑坡   {rec['positive_pixels']:,} / {rec['pixel_count']:,} 像元   ·   {rec['positive_fraction']:.2%}",27,bold=True)
        label(d,(1085,928),f"输入网格   {rgb.width} × {rgb.height} 像元   ·   WGS 84",22,MUTED)
        stroke(d,53,983,1867)
        label(d,(53,996),"影像 / DORA v1.1 · Landslide4Sense（Ghorbanzadeh 等），Contains modified Copernicus Sentinel data。地形输入 / Landslide4Sense。",18,MUTED)
        label(d,(53,1032),"预测 / DORA SegFormer；权重使用 NVIDIA Source Code License。图示比例尺按 WGS 84 椭球面在图中所示纬度计算。",17,MUTED)
        f=OUT/f"{name}_overlay.png"
        img.save(f)
        files.append(f)
    return files


def triptych(source,final,date_scope,label_name):
    sources=read(OUT/"input_manifest.json")["shuicheng"]
    raw=[rgb_input(sources[s]["stack"]["path"]) for s in ("pre","post")]
    rgb=stretch(raw)
    rec=final["post"]
    panels=[*rgb,with_mask(rgb[1],rec["mask_path"])]
    pos=read(PREP/"N15"/"aoi.json")["scenes"][0]
    with rasterio.open(sources["post"]["stack"]["path"]) as ds:
        col,row=(~ds.transform)*tuple(pos["center_easting_northing_m"])
    img,d=canvas(f"水城「7·23」滑坡  ·  {label_name}",date_scope+"    /    Sentinel-2B L1C    /    4 km × 4 km    /    10 m 网格")
    for i,(title,pic) in enumerate(zip(["灾前  ·  2019-07-01","灾后  ·  2019-07-31","灾后  ·  滑坡预测叠加"],panels)):
        left=53+i*619
        top=222
        w=574
        label(d,(left,165),title,28,bold=True)
        img.paste(pic.resize((w,w),Image.Resampling.NEAREST),(left,top))
        scale(d,left+18,top+w-19,w*500/4000,"500 m")
        if i!=0:
            cx,cy=left+col/400*w,top+row/400*w
            rad=150*w/4000
            for width,color in ((5,INK),(2,MINT)):
                d.ellipse((cx-rad,cy-rad,cx+rad,cy+rad),outline=color,width=width)
                d.line((cx-6,cy,cx+6,cy),fill=color,width=width)
                d.line((cx,cy-6,cx,cy+6),fill=color,width=width)
    d.rectangle((55,836,80,854),fill=RED)
    label(d,(94,820),"滑坡预测",24)
    d.ellipse((269,832,296,859),outline="#138d87",width=3)
    label(d,(311,820),"文献参考点及 150 m 对照圈",24)
    dist=rec["nearest_positive_footprint_distance_m"]
    dist_txt="无正像元" if dist is None else f"{dist:,.1f} m"
    label(d,(54,875),f"灾后预测 {rec['positive_area_m2']:,} m²    ·    最近足迹 {dist_txt}    ·    圈内面积  灾前 {final['pre']['within_150m_center_area_m2']:,} m²  /  灾后 {rec['within_150m_center_area_m2']:,} m²",25,bold=True)
    label(d,(54,915),f"预测覆盖为文献滑坡面积的 {rec['prediction_to_published_reference_area_ratio']:.2f} 倍；预测正像元中 {rec['fraction_of_positive_inside_cloud']:.2%} 位于产品云掩膜内。",20,MUTED)
    stroke(d,53,947,1867)
    label(d,(53,961),"Contains modified Copernicus Sentinel data (2019) · Copernicus Sentinel 开放条款。模型 / DORA v1.1 SegFormer，NVIDIA Source Code License。",18,MUTED)
    label(d,(53,994),"Terrain / produced using Copernicus WorldDEM-30 © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.",15,MUTED)
    label(d,(53,1027),"参考 / Li Song et al., DOI 10.1007/s10346-022-01956-x。底图始终使用相同的原始 RGB 输入和显示色阶。",17,MUTED)
    return img


def compare(n,after):
    # Paired triptychs at matching scales; each is displayed as three adjacent maps.
    img,d=canvas("水城滑坡  ·  对齐前后三联图","同一 AOI、成像日期、RGB 色阶和模型参数；显示对齐前后的预测位置与面积")
    s=read(OUT/"input_manifest.json")["shuicheng"]
    rgb=stretch([rgb_input(s[p]["stack"]["path"]) for p in ("pre","post")])
    sets=[("N15  ·  原始输入",n["before"],53),("N15b  ·  尺度复测",after,983)]
    for title,nums,left in sets:
        label(d,(left,217),title,32,bold=True)
        for i,(tag,mapim) in enumerate(zip(["灾前影像","灾后影像","灾后预测"],[*rgb,with_mask(rgb[1],nums["post"]["mask_path"])])):
            x=left+i*300
            w=284
            y=378
            label(d,(x,325),tag,24,MUTED)
            img.paste(mapim.resize((w,w),Image.Resampling.NEAREST),(x,y))
            if i==2:
                r=150/4000*w
                cx,cy=x+w/2,y+w/2
                for thick,c in ((4,INK),(2,MINT)):
                    d.ellipse((cx-r,cy-r,cx+r,cy+r),outline=c,width=thick)
            scale(d,x+12,y+w-14,500/4000*w,"500 m")
        post=nums["post"]
        near=post["nearest_positive_footprint_distance_m"]
        near_txt="无正像元" if near is None else f"{near:,.1f} m"
        label(d,(left,706),f"灾后预测面积   {post['positive_area_m2']:,} m²",29,bold=True)
        label(d,(left,762),f"距参考点最近足迹   {near_txt}",26)
        label(d,(left,812),f"圈内面积   灾前 {nums['pre']['within_150m_center_area_m2']:,} m²   /   灾后 {post['within_150m_center_area_m2']:,} m²",23)
    stroke(d,53,905,1867)
    label(d,(53,920),"红色为模型预测，青色为参考点 150 m 邻域。影像为 2019-07-01 与 2019-07-31 同一 4 km 方框，输出网格 10 m。",21,MUTED)
    label(d,(53,975),"Contains modified Copernicus Sentinel data (2019) · Copernicus Sentinel 开放条款。模型 / DORA v1.1 SegFormer，NVIDIA Source Code License。",17,MUTED)
    label(d,(53,1008),"Terrain / produced using Copernicus WorldDEM-30 © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.",15,MUTED)
    label(d,(53,1040),"参考点与面积 / Li Song et al., DOI 10.1007/s10346-022-01956-x。",16,MUTED)
    return img


def main():
    n=read(OUT/"numbers.json") if (OUT/"numbers.json").exists() else read(OUT/"scale_pending.json")
    files=references(n)
    if n.get("refit_performed"):
        after=n["after"]
        img=triptych(n,after,"N15b","尺度复测")
        after_file=OUT/"shuicheng_triptych.png"
        img.save(after_file)
        pair=OUT/"shuicheng_before_after.png"
        compare(n,after).save(pair)
        files.extend([after_file,pair])
    dump("figures.json",dict(files=[dict(path=str(p),sha256=sha(p),dimensions=list(Image.open(p).size)) for p in files],
         display="RGB bands B04/B03/B02; original inputs, percentile stretch (1,98.5), gamma exponent 0.82.",
         scale="WGS 84 local horizontal geodesic for Japan; projected 10 m pixels for Shuicheng."))


if __name__=="__main__":
    main()
