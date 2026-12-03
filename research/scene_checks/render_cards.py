"""Render three N17 scenario cards locally from the archived N15b evidence."""

import argparse
import hashlib
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

INPUTS = {
    "N15b/B/numbers.json": "5ee75a6c347c5a2c1cd540d85a0f0b11ec207136c7abfd66ba2dfb7e71171911",
    "N15b/C/numbers.json": "39144b824e51f4aec9ee05b501064a60ad4b15ad63acfe6c2bda513767b23726",
    "N15b/B/shuicheng_triptych.png": "07e69d2861e344eaf46e3ca13c077ded1d8757471f2e3ca2c71b970788cb3a61",
    "N15b/C/triptych.png": "52adde4ce5fc73ad7508e61260de280735cb4b647e1fdc30aa289bc74a46555e",
}
INK, SECONDARY, RULE, PAPER = "#172e32", "#475e60", "#a7b6b0", "#f6f6f0"
LIGHT = {"黄": ("#805300", "#f5d688"), "绿": ("#14674b", "#c8e8d5"), "红": ("#a23930", "#f4d5cc")}
DEM = ("Terrain: produced using Copernicus WorldDEM-30 © DLR e.V. 2010–2014 and © Airbus Defence and Space "
       "GmbH 2014–2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.")


def light(available: bool, passed: bool, area_ratio: float | None, cloud_fraction: float | None) -> str:
    if not available or not passed:
        return "红"
    if (area_ratio is not None and area_ratio > 2) or (cloud_fraction is not None and cloud_fraction > 0.1):
        return "黄"
    return "绿"


@lru_cache(maxsize=64)
def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


class Card:
    def __init__(self, name, subtitle, status, regular, bold):
        self.image = Image.new("RGB", (1920, 1080), PAPER)
        self.draw = ImageDraw.Draw(self.image)
        self.regular, self.bold = regular, bold
        self.accent, tint = LIGHT[status]
        self.draw.rectangle((0, 0, 1920, 13), fill=self.accent)
        self.text(64, 53, "灾害影像体检", 28, self.accent, bold=True)
        self.text(64, 108, name, 68, bold=True)
        self.text(66, 203, subtitle, 28, SECONDARY)
        self.draw.rounded_rectangle((1640, 74, 1855, 170), radius=45, fill=tint)
        self.draw.ellipse((1673, 108, 1701, 136), fill=self.accent)
        self.text(1722, 98, status + "灯", 43, self.accent, bold=True)
        self.draw.line((64, 260, 1856, 260), fill=RULE, width=2)

    def text(self, x, y, value, size, fill=INK, bold=False):
        chosen = font(self.bold if bold else self.regular, size)
        bounds = self.draw.textbbox((x, y), value, font=chosen, anchor="lt")
        if bounds[2] > 1872 or bounds[3] > 1060:
            raise ValueError(f"text exceeds card bounds at {x},{y}")
        self.draw.text((x, y), value, font=chosen, fill=fill, anchor="lt")

    def map(self, source, bounds, legend):
        with Image.open(source) as triptych:
            if triptych.size != (1920, 1080):
                raise ValueError("unexpected upstream triptych geometry")
            panel = triptych.crop(bounds).resize((592, 592), Image.Resampling.NEAREST)
        self.image.paste(panel, (65, 304))
        self.text(65, 913, legend, 21, SECONDARY)

    def findings(self, metric, caption, observations):
        self.text(740, 312, metric, 105, self.accent, bold=True)
        self.text(745, 448, caption, 35, bold=True)
        self.draw.line((745, 526, 1855, 526), fill=RULE, width=2)
        for i, (label, line1, line2) in enumerate(observations):
            y = 556 + i * 125
            self.text(745, y, label, 22, self.accent, bold=True)
            self.text(745, y + 35, line1, 29)
            if line2:
                self.text(745, y + 77, line2, 24, SECONDARY)

    def credits(self, lines):
        self.draw.line((64, 958, 1856, 958), fill=RULE, width=2)
        for i, line in enumerate(lines):
            self.text(65, 975 + i * 27, line, 16, SECONDARY)


def render(prep: Path, output: Path, regular: Path, bold: Path) -> None:
    for rel, digest in INPUTS.items():
        if hashlib.sha256((prep / rel).read_bytes()).hexdigest() != digest:
            raise ValueError(f"upstream evidence SHA mismatch: {rel}")
    b = json.loads((prep / "N15b/B/numbers.json").read_bytes())
    c = json.loads((prep / "N15b/C/numbers.json").read_bytes())
    output.mkdir(parents=True, exist_ok=True)
    evidence = {}

    def save(name, page, status, metrics):
        target = output / (name + ".png")
        page.image.save(target, format="PNG")
        with Image.open(target) as check:
            check.load()
            if check.size != (1920, 1080) or check.mode != "RGB":
                raise ValueError("card geometry")
        evidence[name] = {"status": status, "metrics": metrics, "file": target.name,
                          "size": [1920, 1080], "bytes": target.stat().st_size,
                          "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}

    post = b["after"]["post"]
    ratio = post["positive_area_m2"] / b["published_area_m2"]
    cloudy = post["predicted_positive_centers_inside_cloud"] / post["positive_pixels"]
    passed = all(b["gates"].values()) and b["video_eligible"] is True
    status = light(True, passed, ratio, cloudy)
    dates = [b["dates_utc"][phase][:10] for phase in ("pre", "post")]
    page = Card("贵州水城 · 鸡场镇滑坡", f"{dates[0]} / {dates[1]}    Sentinel-2B MSI L1C    ·    10 m 网格", status, regular, bold)
    page.map(prep / "N15b/B/shuicheng_triptych.png", (1291, 222, 1865, 796),
             "红色为预测滑坡，青圈为文献参考点周围 150 m。")
    page.findings(f"{ratio:.2f} 倍", "全区预测面积与文献面积之比", [
        ("位置", f"对齐后覆盖文献参考点，150 m 圈内预测 {post['within_150m_center_area_m2']:,} m²。", ""),
        ("偏差", f"全区预测 {post['positive_area_m2']:,} m²，文献记录 {b['published_area_m2']:,} m²。",
         f"预测正像元中 {cloudy:.2%} 落入产品云掩膜。"),
        ("使用建议", "位置可参考，面积不可用。", "量算滑坡面积前，需用清晰高分影像或现场边界复核。"),
    ])
    page.credits(["Contains modified Copernicus Sentinel data (2019). DORA v1.1 / Landslide4Sense，Li Song 等，DOI 10.1007/s10346-022-01956-x。", DEM])
    save("shuicheng", page, status, {"gate_pass": passed, "area_ratio": ratio, "cloud_fraction": cloudy, "dates": dates})

    h = c["huarong"]
    acq = h["acquisitions"]
    dates = [acq[phase]["acquired_utc"][:10] for phase in ("pre", "post")]
    delay = (date.fromisoformat(dates[1]) - date(2024, 7, 5)).days
    status = light(all(dates), h["video_eligible"], None, None)
    page = Card("湖南华容 · 团洲垸溃堤", f"{dates[0]} / {dates[1]}    Sentinel-1A IW VV RTC    ·    {h['pixel_spacing_m']} m 网格", status, regular, bold)
    page.map(prep / "N15b/C/triptych.png", (1284, 226, 1872, 814),
             "蓝色为新增淹没，黄圈为溃口点周围 1 km。")
    page.findings(f"{h['flood_area_m2'] / 1e6:.4f} km²", "两期同轨雷达检出的新增淹没", [
        ("空间范围", f"溃口点周围 1 km 内检出 {h['center_1000m_component_count']} 个连通块。", "统计范围为 10 km × 10 km 方框。"),
        ("观测时间", f"灾后影像摄于溃堤后第 {delay} 天。", "所用方法为经典雷达变化检测，独立于 DORA。"),
        ("使用建议", "可展示观测时点的淹没范围。", "城区受淹未验证，需结合应急调查或现场记录复核。"),
    ])
    page.credits(["Sentinel-1 RTC, Catalyst / Microsoft Planetary Computer, CC BY 4.0. Contains modified Copernicus Sentinel data (2024).",
                  "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium, CC BY 4.0.", DEM])
    save("huarong", page, status, {"gate_pass": h["video_eligible"], "area_ratio": None, "cloud_fraction": None,
                                   "flood_area_m2": h["flood_area_m2"], "days_after_breach": delay, "dates": dates})

    r = c["rongjiang"]
    before = max(r["closest_before"], key=lambda row: row["utc_date"])
    after = min(r["closest_after"], key=lambda row: row["utc_date"])
    left, right = abs(before["days_from_event_local_date"]), after["days_from_event_local_date"]
    gap = (date.fromisoformat(after["utc_date"]) - date.fromisoformat(before["utc_date"])).days
    window = r["inventory_window"]
    status = light(r["radar_pair"] is not None, r["eligibility"], None, None)
    page = Card("贵州榕江 · 县城洪灾", f"{window[0]} 至 {window[1]}    Sentinel-1 过境核查    ·    计划 10 m 网格，缺景", status, regular, bold)
    page.draw.rounded_rectangle((65, 304, 658, 896), radius=8, fill="#e9ede6")
    page.text(95, 350, "最近两次可见过境", 31, bold=True)
    y0, y1 = 445, 796
    page.draw.line((140, y0, 140, y1), fill=RULE, width=5)
    for y, label, day, color in ((y0, "灾前过境", before["utc_date"], SECONDARY),
                                 (y0 + round((y1 - y0) * left / gap), "洪灾发生", "2025-06-24", page.accent),
                                 (y1, "灾后过境", after["utc_date"], SECONDARY)):
        page.draw.ellipse((126, y-14, 154, y+14), fill=color)
        page.text(186, y-20, label, 28, color, bold=True)
        page.text(186, y+21, day, 24, SECONDARY)
    page.text(65, 913, "同一县城 AOI；时间间隔按实际采集日期计算。", 21, SECONDARY)
    page.findings(f"{gap} 天", "最近灾前、灾后 Sentinel-1 过境间隔", [
        ("事件时效", f"最近灾前影像早 {left} 天，最近灾后影像晚 {right} 天。", ""),
        ("目录核对", f"三方目录在检索期内均记录 {len(r['passes_in_full_inventory'])} 次过境。", "县城窗口内缺少影像对，受淹面积未测。"),
        ("使用建议", "可考虑国产雷达，或申请应急观测数据。", "计划网格大小仅用于选景，实际成图分辨率未测。"),
    ])
    page.credits(["目录来源：Microsoft Planetary Computer（RTC、GRD）、ESA Copernicus Data Space Ecosystem、Alaska Satellite Facility。"])
    save("rongjiang", page, status, {"available_pair": r["radar_pair"] is not None, "gate_pass": r["eligibility"],
                                    "area_ratio": None, "cloud_fraction": None, "gap_days": gap,
                                    "days_before": left, "days_after": right, "inventory_window": window})
    record = {"schema": "n17-scene-cards-v1", "inputs_sha256": INPUTS, "cards": evidence}
    (output / "scene_cards.json").write_bytes((json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prep-root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--regular", type=Path, default=Path("C:/Windows/Fonts/msyh.ttc"))
    parser.add_argument("--bold", type=Path, default=Path("C:/Windows/Fonts/msyhbd.ttc"))
    args = parser.parse_args()
    render(args.prep_root, args.out, args.regular, args.bold)
