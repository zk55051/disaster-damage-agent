"""Evaluate the saved fixed-model masks against the pre-agreed point reference and draw a triptych."""
import json
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image, ImageDraw, ImageFont

from select_shuicheng import HASH, OUT, PREP, dump, sha

PAPER = "#f7f6f0"
INK = "#192d31"
MUTED = "#456066"
HILITE = (246, 99, 59)
REF = (75, 241, 224)
FIGURE = OUT / "shuicheng_triptych.png"


def read_json(filename):
    return json.loads((OUT/filename).read_bytes())


def write_figure(numbers, rgbs, mask, ref_rc):
    canvas = Image.new("RGB", (1920,1080), PAPER)
    d = ImageDraw.Draw(canvas)
    fonts = Path("C:/Windows/Fonts")
    def label(x, y, content, size, color=INK, bold=False):
        font = ImageFont.truetype(str(fonts / ("msyhbd.ttc" if bold else "msyh.ttc")), size)
        d.text((x, y), content, font=font, fill=color)
    def line(x1,y1,x2,y2,fill,width):
        d.line((x1,y1,x2,y2),fill=fill,width=width)
    label(48,26,"水城「7·23」滑坡",50,bold=True)
    label(515,52,"贵州六盘水 · 鸡场镇坪地村",26,MUTED)
    label(49,101,"Sentinel-2 L1C 真彩色影像   /   4 km × 4 km   /   输出网格 10 m",24,MUTED)
    line(48,155,1872,155,"#9caaa9",2)
    offsets = [48,668,1288]
    top, w = 231, 584
    images = []
    merged = np.concatenate([r.reshape(-1,3) for r in rgbs])
    low = np.percentile(merged, 1.0, axis=0)
    high = np.percentile(merged, 98.5, axis=0)
    for rgb in rgbs:
        values = np.clip((rgb-low)/np.maximum(high-low,1),0,1) ** 0.82
        images.append(Image.fromarray(np.round(values*255).astype("uint8")).resize((w,w),Image.Resampling.BILINEAR))
    overlay = np.asarray(images[1]).astype(float).copy()
    m = np.array(Image.fromarray((mask*255).astype("uint8")).resize((w,w),Image.Resampling.NEAREST))>0
    overlay[m] = overlay[m]*0.35 + np.array(HILITE)*0.65
    images.append(Image.fromarray(np.round(overlay).astype("uint8")))
    heads = ["灾前影像","灾后影像","灾后预测"]
    dates = [numbers["periods"]["pre"]["acquisition_utc"][:10],numbers["periods"]["post"]["acquisition_utc"][:10],
             "DORA · seg.landslide_ms"]
    for i, left in enumerate(offsets):
        label(left,174,heads[i],31,bold=True)
        label(left+155,188,dates[i],21,MUTED)
        canvas.paste(images[i],(left,top))
        if i==2:
            x, y = left+ref_rc[1]*w/400, top+ref_rc[0]*w/400
            rad=150*w/4000
            for sw, co in [(5,INK),(2,REF)]:
                d.ellipse((x-rad,y-rad,x+rad,y+rad),outline=co,width=sw)
                d.line((x-6,y,x+6,y),fill=co,width=sw)
                d.line((x,y-6,x,y+6),fill=co,width=sw)
        d.rounded_rectangle((left+10,top+w-49,left+121,top+w-11),radius=4,fill="#1c3235")
        xx, yy = left+19, top+w-19
        line(xx,yy,xx+round(w/8),yy,"white",3)
        for tick in (xx,xx+round(w/8)):
            line(tick,yy-5,tick,yy+1,"white",2)
        label(xx+7, yy-28, "500 m",16,"white",True)
    post, pre = numbers["periods"]["post"],numbers["periods"]["pre"]
    label(48,837,f"产品云掩膜覆盖 AOI 的 {pre['aoi_cloud_fraction']*100:.1f}%",25)
    label(668,837,f"产品云掩膜覆盖 AOI 的 {post['aoi_cloud_fraction']*100:.1f}%",25)
    d.rectangle((1288,849,1312,866),fill=HILITE)
    label(1323,837,"滑坡预测",24)
    d.ellipse((1495,847,1519,871),outline="#198c87",width=3)
    label(1530,837,"参考点及 150 m 对照圈",24)
    closest=post["nearest_positive_footprint_distance_m"]
    distance_text="无正像元" if closest is None else f"{closest:.1f} m"
    label(48,903,f"灾后 AOI 预测 {post['positive_area_m2']:,} m²    ·    距参考点最近 {distance_text}    ·    对照圈内灾前 {pre['within_150m_center_area_m2']:,} m²，灾后 {post['within_150m_center_area_m2']:,} m²",26,bold=True)
    line(48,966,1872,966,"#9caaa9",2)
    label(48,976,"影像 / Contains modified Copernicus Sentinel data (2019) · Copernicus Sentinel 开放条款。制图 / DORA N15；参考 / Li Song et al., DOI 10.1007/s10346-022-01956-x。",16,MUTED)
    label(48,1008,"地形 / produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.",15,MUTED)
    label(48,1038,"模型 / DORA v1.1 · SegFormer，NVIDIA Source Code License（非商业）  |  三幅影像使用同一 RGB 显示色阶。",16,MUTED)
    canvas.save(FIGURE)


def main():
    if sha(PREP/"aoi.json") != HASH:
        raise ValueError("AOI identity changed")
    scene = json.loads((PREP/"aoi.json").read_bytes())["scenes"][0]
    ref = read_json("reference_decision.json")
    if not ref["user_confirmed_before_inference"] or ref["reference_center_wgs84"] != scene["center_lon_lat"]:
        raise ValueError("reference not confirmed for this AOI")
    stack = read_json("stack_receipt.json")
    call = read_json("inference.json")
    radius = 150
    numbers = dict(scene="2019-07-23 Guizhou Shuicheng landslide", area_unit="m2", distance_unit="m",
        pixel_size_m=10, aoi_area_m2=16000000, aoi_sha256=HASH, reference_file_sha256=sha(OUT/"reference_decision.json"),
        reference_point_lon_lat=ref["reference_center_wgs84"], reference_area_m2=ref["reference_area_m2"],
        reference_area_source=ref["source"], projected_crs=scene["projected_crs"], control_radius_m=radius, device=call["device"],
        control_definition="positive pixel centers within the 150 m circle around the literature point; not the landslide boundary",
        outside_control_interpretation="predictions outside the reference neighborhood may include true landslide; not a measured false-positive area",
        periods={})
    x0,y0 = scene["center_easting_northing_m"]
    rgbs=[]
    for side in ("pre","post"):
        info=stack["periods"][side]
        times=call["phases"][side]
        mask_path=OUT/f"{side}_mask.tif"
        if sha(mask_path)!=times["mask_sha256"] or sha(Path(info["path"]))!=times["input_sha256"] or info["sha256"]!=times["input_sha256"]:
            raise ValueError("masks must match recorded inference and stack")
        with rasterio.open(info["path"]) as src, rasterio.open(mask_path) as pred:
            if (src.transform!=pred.transform or src.shape!=pred.shape or src.crs!=pred.crs or src.crs!=scene["projected_crs"] or
                list(src.transform.to_gdal()) != scene["gdal_geotransform"] or src.descriptions[-2:]!=("slope_deg","elevation_m")):
                raise ValueError("grid or channel metadata disagreement")
            t=src.transform
            rr,cc=np.indices(pred.shape)
            px,py=t*(cc+0.5,rr+0.5)
            values=pred.read(1)
            if not np.isin(values,[0,255]).all():
                raise ValueError("unexpected predicted class")
            pos=values==255
            rgbs.append(np.moveaxis(src.read([4,3,2]),0,-1))
        inside=np.hypot(px-x0,py-y0)<=radius
        dx=np.maximum(abs(px-x0)-t.a/2,0)
        dy=np.maximum(abs(py-y0)-abs(t.e)/2,0)
        nearest=float(np.hypot(dx[pos],dy[pos]).min()) if pos.any() else None
        pixel_area=int(abs(t.a*t.e))
        total=int(pos.sum())*pixel_area
        inner=int((inside&pos).sum())*pixel_area
        numbers["periods"][side]=dict(product=info["product_id"],acquisition_utc=info["acquisition_utc"],
            aoi_cloud_fraction=info["cloud_fraction_of_aoi"],positive_area_m2=total,
            within_150m_center_area_m2=inner,outside_150m_center_area_m2=total-inner,
            center_control_grid_area_m2=int(inside.sum())*pixel_area,
            nearest_positive_footprint_distance_m=nearest, aoi_prediction_to_published_reference_area_ratio=total/ref["reference_area_m2"],
            elapsed_s=times["elapsed_s"],torch_peak_allocated_bytes=times["torch_peak_allocated_bytes"],
            torch_peak_reserved_bytes=times["torch_peak_reserved_bytes"],mask_sha256=times["mask_sha256"],input_sha256=times["input_sha256"])
    pre,post=[numbers["periods"][side]["within_150m_center_area_m2"] for side in ("pre","post")]
    ratio=pre/post if post else None
    near=numbers["periods"]["post"]["nearest_positive_footprint_distance_m"]
    catalog=read_json("catalog_crosscheck.json")
    gates=dict(end_to_end_inputs_checked=True,post_distance_le_150m=near is not None and near<=150,
               pre_control_less_than_20pct_of_post=ratio is not None and ratio<0.20)
    if not catalog["all_official_catalog_times_screened"]:
        raise ValueError("unresolved catalogue discrepancy")
    numbers.update(gates=gates, pre_to_post_reference_neighborhood_ratio=ratio,video_eligible=all(gates.values()),
                   reference_boundary_polygon_available=False,reference_neighborhood_shared_area_m2=numbers["periods"]["post"]["center_control_grid_area_m2"],
                   pooled_display_percentiles=[1,98.5],display_gamma_exponent=0.82)
    col,row=(~t)*(x0,y0)
    write_figure(numbers,rgbs,pos,(row,col))
    numbers["triptych_sha256"]=sha(FIGURE)
    numbers["triptych_path"]=str(FIGURE)
    dump(OUT/"numbers.json",numbers)
    print(json.dumps({"video_eligible":numbers["video_eligible"],"ratio":ratio,"distance_m":near,
                      "post_m2":numbers["periods"]["post"]["positive_area_m2"],"pre_circle_m2":pre,"post_circle_m2":post}))


if __name__=="__main__":
    main()
