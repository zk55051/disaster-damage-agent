"""Optical intake checks and case-bound preprocessing receipts."""

from __future__ import annotations

import hashlib
import json
import warnings
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile
from scipy import ndimage as ndi

from ddagent.data.io import read_json
from ddagent.hashing import sha256_bytes
from ddagent.ledger.store import write_json

if TYPE_CHECKING:
    from ddagent.product.cases import RegisteredCase

REFERENCE = Path(__file__).parent / "assets" / "xbd_health_reference.json"
REFERENCE_SHA256 = "a3b2fbda709b89e386676c8337ac5ad1546b942e5d31e620841f7818fb804d2f"
LAMPS = {"green": "绿灯", "yellow": "黄灯", "red": "红灯"}
PHASES = {"pre": "灾前", "post": "灾后"}
NOTE = "分辨率阈值以模型说明中的 0.8 米为依据，属于未经验证的工程规则。外观参考采用 xBD 开发影像。疑似云雾为粗略指标。"
SIDECAR = "image_health.json"
PREPROCESS_SIDECAR = "preprocess.json"


class HealthRejected(ValueError):
    def __init__(self, card: dict) -> None:
        self.card = card
        super().__init__("红灯 · 拒绝登记\n" + render_card_text(card))


def _smooth_bright(bands: np.ndarray, valid: np.ndarray) -> np.ndarray:
    minimum = bands.min(axis=0)
    bright = valid & (minimum >= 200) & (bands.max(axis=0) - minimum <= 25)
    if not bright.any():
        return bright
    gray = bands.mean(axis=0, dtype=np.float32)
    gradient = np.zeros_like(gray)
    for axis in (0, 1):
        left = (slice(None, -1), slice(None)) if axis == 0 else (slice(None), slice(None, -1))
        right = (slice(1, None), slice(None)) if axis == 0 else (slice(None), slice(1, None))
        step = np.abs(gray[right] - gray[left]) * (valid[right] & valid[left])
        np.maximum(gradient[left], step, out=gradient[left])
        np.maximum(gradient[right], step, out=gradient[right])
    avg = ndi.uniform_filter(gradient, size=5)
    variance = ndi.uniform_filter(gradient * gradient, size=5) - avg * avg
    sharp = (gradient >= 24) & (variance >= 36)
    # Smooth interiors also occur on metal roofs. A bright patch enclosed
    # mostly by sharp edges is different from a diffuse cloud transition.
    labels, count = ndi.label(bright)
    rim = bright & ~ndi.binary_erosion(bright | ~valid, border_value=1)
    lengths = np.bincount(labels[rim], minlength=count + 1)
    crisp = np.bincount(labels[rim & ndi.maximum_filter(sharp, size=3)], minlength=count + 1)
    sharp_roof = (lengths >= 4) & (crisp >= .60 * lengths)
    return bright & ~sharp & ~sharp_roof[labels]


def describe_rgb(bands: np.ndarray, valid_mask: np.ndarray | None = None) -> dict:
    """Measure the valid footprint. Keep the unmasked RGB fingerprint for reference-set leave-out."""
    _, height, width = bands.shape
    if valid_mask is None:
        black = ~bands.any(axis=0)
        edge = np.zeros_like(black)
        edge[[0, -1], :] = black[[0, -1], :]
        edge[:, [0, -1]] = black[:, [0, -1]]
        valid = ~ndi.binary_propagation(edge, mask=black)
    else:
        valid = np.asarray(valid_mask, dtype=bool)
    if valid.shape != (height, width) or not valid.any():
        raise ValueError("影像缺少有效像元")
    valid_count = int(valid.sum())
    moments = []
    for band in bands:
        values = band if valid_count == valid.size else band[valid]
        moments.append((float(values.mean()), float(values.std())))
    features = [v[0] for v in moments] + [v[1] for v in moments]
    cloud_count = 0
    # Keep temporary texture arrays bounded even on an 8192-pixel mosaic.
    for y in range(0, height, 1024):
        for x in range(0, width, 1024):
            y0, x0 = max(0, y - 32), max(0, x - 32)
            window = np.s_[y0:y+1056, x0:x+1056]
            cloud = _smooth_bright(bands[:, window[0], window[1]], valid[window])
            cloud_count += int(cloud[y-y0:y-y0+min(1024, height-y), x-x0:x-x0+min(1024, width-x)].sum())
    digest = hashlib.sha256(f"{width}x{height}:RGB\n".encode())
    for band in bands:
        digest.update(np.ascontiguousarray(band))
    return {"features": features, "cloud_fraction": cloud_count / valid_count,
            "valid_pixels": valid_count, "pixel_sha256": digest.hexdigest()}


def resolution_status(gsd: float) -> str:
    if .4 <= gsd <= 1.2:
        return "green"
    return "yellow" if .05 <= gsd <= 2 else "red"


def appearance_status(distance: float) -> str:
    if distance <= 3:
        return "green"
    return "yellow" if distance <= 5 else "red"


def cloud_status(fraction: float) -> str:
    if fraction < .05:
        return "green"
    return "yellow" if fraction <= .2 else "red"


def _date(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("影像日期须为 YYYY-MM-DD")
    try:
        valid = date.fromisoformat(value).isoformat() == value
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("影像日期须为 YYYY-MM-DD")
    return value


def _metric(value: float, status: str, reason: str) -> dict:
    return {"value": value, "status": status, "reason": reason}


def assess(pre: dict, post: dict, gsd: float, pre_date: str | None = None, post_date: str | None = None,
           *, preprocess: dict | None = None) -> dict:
    dates = {"pre": _date(pre_date), "post": _date(post_date)}
    data = REFERENCE.read_bytes()
    if sha256_bytes(data) != REFERENCE_SHA256:
        raise ValueError("影像体检参考统计校验失败，请恢复已登记的参考文件。")
    rows = json.loads(data)["rows"]
    hashes = {pre["pixel_sha256"], post["pixel_sha256"]}
    exclude = {row["tile"] for row in rows if row["pixel_sha256"] in hashes}
    matrix = np.array([row["features"] for row in rows if row["tile"] not in exclude])
    median = np.median(matrix, axis=0)
    mad = np.median(np.abs(matrix - median), axis=0)
    if np.any(mad <= 0):
        raise ValueError("参考集的 MAD 为零，无法计算外观偏离。")
    images, reasons, statuses = {}, [], []
    order = ("green", "yellow", "red")
    source_gsd = preprocess["source_gsd_m"] if preprocess else gsd
    resolution = max((resolution_status(value) for value in (source_gsd, gsd)), key=order.index)
    scale_text = f"影像分辨率 {source_gsd:g} 米/像元"
    if preprocess and preprocess["resampled"]:
        scale_text += f"，已抗混叠重采样至 {gsd:g} 米/像元"
    registration = preprocess["registration"] if preprocess else None
    if registration:
        statuses.append(registration["status"])
        if registration["status"] != "green":
            reasons.append(registration["reason"])
    for role, observation in (("pre", pre), ("post", post)):
        distance = float(np.max(np.abs(observation["features"] - median) / (1.4826 * mad)))
        cloud = observation["cloud_fraction"]
        g, d, c = resolution, appearance_status(distance), cloud_status(cloud)
        g_reason = {"green": "处于适用范围", "yellow": "需结合工作尺度复核", "red": "超出单栋建筑准入范围"}[g]
        d_reason = {"green": "接近开发参考影像", "yellow": "偏离开发参考影像", "red": "显著偏离开发参考影像"}[d]
        c_reason = {"green": "疑似云雾较少", "yellow": "疑似有云雾遮挡", "red": "疑似云雾遮挡较多"}[c]
        checks = {
            "resolution": _metric(gsd, g, f"{scale_text}，{g_reason}。"),
            "appearance": _metric(distance, d, f"最大稳健 z 值 {distance:.2f}，{d_reason}。"),
            "cloud": _metric(cloud, c, f"疑似云雾占比 {cloud:.2%}，{c_reason}（粗略指标）。"),
        }
        images[role] = checks
        for check in checks.values():
            statuses.append(check["status"])
            if check["status"] != "green":
                reasons.append(f"{PHASES[role]}影像：{check['reason']}")
    if dates["pre"] and dates["post"] and dates["post"] < dates["pre"]:
        statuses.append("red")
        reasons.append("灾后日期早于灾前日期，请检查影像顺序和声明日期。")
    status = max(statuses, key=order.index)
    advice = {"red": "请核对影像顺序与配准，选用同一区域、少云的灾前和灾后光学影像。多云地区可考虑雷达。",
              "yellow": "允许登记。请优先人工复核受影响区域，结合原始影像解读统计。",
              "green": "可以登记，结合灾前、灾后影像复核模型输出。"}[status]
    if max(gsd, source_gsd) > 2:
        advice = "分辨率过粗，无法开展单栋房屋损毁分级。建议改用区域级洪水或滑坡范围初筛，多云地区可考虑雷达。"
    return {"status": status, "dates": dates, "images": images, "registration": registration,
            "reasons": reasons or ["双期影像体检通过。"],
            "advice": advice, "note": NOTE, "reference_sha256": REFERENCE_SHA256,
            "excluded_tiles": sorted(exclude), "reference_images": len(matrix)}


def render_card_text(card: dict) -> str:
    lines = [f"影像体检 · {LAMPS[card['status']]}"]
    for role, checks in card["images"].items():
        lines.append(f"{PHASES[role]}影像（{card['dates'][role] or '日期未声明'}）")
        lines.extend(f"  {LAMPS[item['status']]}　{item['reason']}" for item in checks.values())
    return "\n".join([*lines, *card["reasons"], card["advice"], card["note"]])


def read_health(case: RegisteredCase) -> dict | None:
    """A legacy case may have no sidecar. The immutable case registration binds each card."""
    from ddagent.product.cases import _local_path

    path = _local_path(case.public_root.parent / SIDECAR)
    try:
        row = read_json(path)
    except FileNotFoundError:
        return None
    if (row["case_id"], row["manifest_sha256"], row["reference_sha256"]) != (
            case.case_id, case.manifest_sha256, REFERENCE_SHA256):
        raise ValueError("影像体检与已登记案例或参考统计不一致")
    return row


def read_preprocess(case: RegisteredCase) -> dict | None:
    """Read the private transformation receipt bound to this registration."""
    from ddagent.product.cases import _local_path

    expected = getattr(case, "preprocess_sha256", None)
    if expected is None:
        return None
    data = _local_path(case.public_root.parent / PREPROCESS_SIDECAR).read_bytes()
    if sha256_bytes(data) != expected:
        raise ValueError("案例预处理回执 SHA-256 不一致")
    receipt = json.loads(data)
    if (receipt["case_id"], receipt["manifest_sha256"]) != (case.case_id, case.manifest_sha256):
        raise ValueError("预处理回执与案例身份不一致")
    return receipt


def backfill_health(case: RegisteredCase) -> dict:
    """Populate an older, verified registration without changing its original record."""
    from ddagent.product.cases import _local_path

    existing = read_health(case)
    if existing is not None:
        return existing
    receipt = read_preprocess(case)
    if receipt is not None:
        observed = receipt["intake_observations"]
        card = assess(observed["pre"], observed["post"], case.gsd_m,
                      receipt["dates"]["pre"], receipt["dates"]["post"], preprocess=receipt)
    else:
        observations = []
        for leaf in (case.pre_rel, case.post_rel):
            path = _local_path(case.public_root / "images" / leaf)
            with (warnings.catch_warnings(), rasterio.Env(GDAL_PAM_ENABLED="NO", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"),
                  MemoryFile(path.read_bytes(), ext=path.suffix) as mem):
                warnings.simplefilter("ignore", NotGeoreferencedWarning)
                with mem.open(driver="PNG" if path.suffix == ".png" else "GTiff") as ds:
                    observations.append(describe_rgb(ds.read((1, 2, 3))))
        card = assess(*observations, gsd=case.gsd_m)
    card.update(case_id=case.case_id, manifest_sha256=case.manifest_sha256)
    write_json(_local_path(case.public_root.parent / SIDECAR), card)
    return card
