"""Render the evidence triptych and a lossless pixel-aligned blind comparison kit."""
import hashlib
import json
from pathlib import Path
import textwrap

import numpy as np
from PIL import Image, ImageDraw, ImageFont


WC = "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium. CC BY 4.0."
DEM = ("produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 "
       "provided under COPERNICUS by the European Union and ESA; all rights reserved.")
INK, PAPER = "#172334", "#f7f8f8"


def font(size, bold=False):
    filename = "msyhbd.ttc" if bold else "msyh.ttc"
    return ImageFont.truetype(str(Path("C:/Windows/Fonts") / filename), size)


def text(draw, xy, s, size, fill=INK, bold=False):
    draw.text(xy, str(s), font=font(size, bold), fill=fill, anchor="lt")


def base_image(db, low, high):
    normal = (np.nan_to_num(db, nan=low) - low) / (high - low)
    gray = np.uint8(np.clip(normal, 0, 1) * 255)
    rgb = np.repeat(gray[..., None], 3, axis=2)
    rgb[~np.isfinite(db)] = [72, 86, 103]
    return rgb


def radar_credit(receipt):
    year = receipt["post"]["acquired_utc"][:4]
    if receipt.get("radar_credit"):
        return receipt["radar_credit"]
    if "RTC" in str(receipt["post"]["data_type"]).upper():
        return f"Sentinel-1 RTC, Catalyst / Microsoft Planetary Computer, CC BY 4.0. Contains modified Copernicus Sentinel data ({year})."
    return f"Sentinel-1 IW GRD · Copernicus Sentinel open data. Contains modified Copernicus Sentinel data ({year})."


def blind_kit(out, bases, aoi, receipt, low, high, title, aoi_hash):
    kit = out / "manual_kit"
    kit.mkdir()
    w, h = aoi["grid_width_px"], aoi["grid_height_px"]
    left, top = 58, 108
    imgs = {}
    for key, label, base in zip(("pre", "post"), ("灾前", "灾后"), bases):
        canvas = Image.new("RGB", (w + 108, h + 230), PAPER)
        canvas.paste(Image.fromarray(base), (left, top))
        draw = ImageDraw.Draw(canvas)
        text(draw, (left, 20), f"{title}  |  {label}雷达图", 30, bold=True)
        text(draw, (left, 67), f"{receipt[key]['acquired_utc']}    VV    10 m 像元    网格间隔 1 km    图上方为格网北", 17)
        interval = int(1000 / aoi["pixel_size_m"])
        for x in range(interval, w, interval):
            for y in range(0, h, 14):
                draw.line((left + x, top + y, left + x, top + min(h - 1, y + 3)), fill="#829fa1")
        for y in range(interval, h, interval):
            for x in range(0, w, 14):
                draw.line((left + x, top + y, left + min(w - 1, x + 3), top + y), fill="#829fa1")
        draw.rectangle((left - 1, top - 1, left + w, top + h), outline=INK)
        y = top + h + 12
        text(draw, (left, y), f"两期共用灰度范围  {low:.1f} 至 {high:.1f} dB      蓝灰为缺测", 15)
        # Long license statements can wrap on the narrower blind canvas.
        for idx, line in enumerate(textwrap.wrap(radar_credit(receipt), width=98)):
            text(draw, (left, y + 34 + idx * 18), line, 12)
        path = kit / f"{key}.png"
        canvas.save(path)
        imgs[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    metadata = {
        "frame_left_top_px": [left, top], "frame_width_height_px": [w, h],
        "aoi_sha256": aoi_hash,
        "blind_png_sha256": imgs, "radar_db_display_range": [low, high],
        "pixel_size_m": aoi["pixel_size_m"], "projected_crs": aoi["projected_crs"],
        "gdal_geotransform": aoi["gdal_geotransform"],
    }
    (kit / "frame.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8", newline="\n")
    (kit / "勾画说明.md").write_text(
        f"# {title}盲测勾画\n\n"
        "先打开 pre.png 和 post.png。两图覆盖完全相同的区域，每格 1 km，每像元 10 m。两图使用同一灰度范围，蓝灰色表示缺测。\n\n"
        "1. 准备好画图工具。开始观察第一张图时，用手机或电脑记下开始时间，精确到秒，同时记录时区。\n"
        "2. 复制 post.png 为 marked.png。比对灾前和灾后，你认为由此次洪水新增淹没的区域，用纯红色填满。常年水体和不能判断的地方保留原图。\n"
        "3. 在原尺寸上使用铅笔或实心填充，颜色设为 RGB(255, 0, 0)，不透明度 100%，关闭抗锯齿。仅在边框内涂色；可以覆盖网格。放大查看不影响原尺寸。不要移动、缩放画布、添加文字或改变其他像素。\n"
        "4. 最后一笔完成并保存 PNG 时记下结束时间。提交 marked.png 和一份 timing.json，写入 start 与 end 两个带时区的完整时间。例如格式可用 YYYY-MM-DDTHH:MM:SS+08:00。没有新增淹水时交回未修改的副本，并注明判定。\n\n"
        "只发本文件夹给勾画队员。队员独立完成后交回协调人统一评分。\n",
        encoding="utf-8", newline="\n")


def make_figures(out, pre, post, flood, built, observed, aoi, stats, receipt):
    fallback = aoi["scene"] == "huarong_tuanzhou_breach"
    title = "湖南华容团洲垸「7·5」溃堤" if fallback else "贵州榕江「6·24」洪水"
    center = "公开资料所载溃口点" if fallback else "县城中心地标"
    location = "团洲垸" if fallback else "古州镇县城"
    extent_km = aoi["side_m"] // 1000
    values = np.concatenate((pre[np.isfinite(pre)], post[np.isfinite(post)]))
    low, high = np.percentile(values, [2, 98])
    if high <= low:
        high = low + 1
    pre_rgb, post_rgb = (base_image(x, low, high) for x in (pre, post))
    overlay = post_rgb.copy()
    overlay[flood] = [5, 160, 196]
    overlay[flood & built] = [255, 167, 58]
    overlay[~observed] = [72, 86, 103]
    canvas = Image.new("RGB", (1920, 1080), PAPER)
    draw = ImageDraw.Draw(canvas)
    text(draw, (48, 32), title, 50, bold=True)
    text(draw, (50, 104), f"Sentinel-1 VV  |  同轨雷达变化检测（不属于 DORA）  |  {location} {extent_km} km × {extent_km} km  |  10 m 网格", 24)
    size, y0 = 588, 226
    entries = [
        ("灾前", receipt["pre"]["acquired_utc"], pre_rgb),
        ("灾后", receipt["post"]["acquired_utc"], post_rgb),
        ("新增淹没范围", "灾后雷达底图", overlay),
    ]
    for i, (panel_title, date_or_subtitle, image) in enumerate(entries):
        x = 48 + i * 618
        text(draw, (x, 172), panel_title, 26, bold=True)
        text(draw, (x + (180 if i == 2 else 80), 180), date_or_subtitle, 16)
        canvas.paste(Image.fromarray(image).resize((size, size), Image.Resampling.NEAREST), (x, y0))
        if i == 2:
            radius = size * (1000 if fallback else 500) / aoi["side_m"]
            cx, cy = x + size / 2, y0 + size / 2
            draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), outline="#e8df78", width=3)
            draw.line((cx-5,cy,cx+5,cy),fill="#e8df78",width=2)
            draw.line((cx,cy-5,cx,cy+5),fill="#e8df78",width=2)
        bar_w = round(size * 2000 / aoi["side_m"])
        bar_x, bar_y = x + 16, y0 + size - 20
        draw.rectangle((bar_x - 5, bar_y - 23, bar_x + bar_w + 5, bar_y + 6), fill="#172334")
        draw.line((bar_x, bar_y, bar_x + bar_w, bar_y), fill="white", width=3)
        text(draw, (bar_x, bar_y - 20), "2 km", 14, fill="white")
    y = 838
    for x, clr, label in [(48, "#05a0c4", "新增淹没"), (260, "#ffa73a", "其中受淹建成区"), (611, "#485667", "缺测或无效")]:
        draw.rectangle((x, y + 4, x + 20, y + 24), fill=clr)
        text(draw, (x + 30, y), label, 22)
    text(draw, (48, 887), f"新增淹没 {stats['flood_area_m2']:,} m²       受淹建成区 {stats['flooded_built_up_area_m2']:,} m²       疑似城区受淹（未验证，单列） {stats['suspected_unverified_built_up_brightening_m2']:,} m²", 23, bold=True)
    note = f"方框以{center}为中心，格网北向上。"
    if fallback:
        note += " 溃口公布点取两位小数，黄圈为公布点周围 1,000 m。"
    for y, line in ((952, radar_credit(receipt)), (978, WC), (1004, DEM), (1030, "Copernicus DEM GLO-30 free licence · ESA WorldCover 2021 v200 · " + note)):
        text(draw, (48, y), line, 15)
    canvas.save(out / "triptych.png")
    blind_kit(out, (pre_rgb, post_rgb), aoi, receipt, float(low), float(high), title, stats["aoi_sha256"])
