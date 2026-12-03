"""Frozen N17 optical intake checks. Reads only the packaged development statistics."""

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


class HealthRejected(ValueError):
    def __init__(self, card: dict) -> None:
        self.card = card
        super().__init__("红灯 · 拒绝登记\n" + render_card_text(card))


def describe_rgb(bands: np.ndarray) -> dict:
    """The validated RGB bands are uint8. All pixels contribute, including black pixels."""
    _, height, width = bands.shape
    features = [float(np.mean(band)) for band in bands] + [float(np.std(band)) for band in bands]
    minimum = bands.min(axis=0)
    cloud = (minimum >= 200) & ((bands.max(axis=0) - minimum) <= 25)
    digest = hashlib.sha256(f"{width}x{height}:RGB\n".encode())
    for band in bands:
        digest.update(np.ascontiguousarray(band))
    return {"features": features, "cloud_fraction": float(cloud.mean()), "pixel_sha256": digest.hexdigest()}


def resolution_status(gsd: float) -> str:
    if .5 <= gsd <= 1.2:
        return "green"
    return "yellow" if .3 <= gsd <= 2 else "red"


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


def assess(pre: dict, post: dict, gsd: float, pre_date: str | None = None, post_date: str | None = None) -> dict:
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
    for role, observation in (("pre", pre), ("post", post)):
        distance = float(np.max(np.abs(observation["features"] - median) / (1.4826 * mad)))
        cloud = observation["cloud_fraction"]
        g, d, c = resolution_status(gsd), appearance_status(distance), cloud_status(cloud)
        g_reason = {"green": "处于适用范围", "yellow": "接近适用边界", "red": "超出准入范围"}[g]
        d_reason = {"green": "接近开发参考影像", "yellow": "偏离开发参考影像", "red": "显著偏离开发参考影像"}[d]
        c_reason = {"green": "疑似云雾较少", "yellow": "疑似有云雾遮挡", "red": "疑似云雾遮挡较多"}[c]
        checks = {
            "resolution": _metric(gsd, g, f"声明分辨率 {gsd:g} 米/像元，{g_reason}。"),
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
    status = max(statuses, key=("green", "yellow", "red").index)
    advice = {"red": "请核对日期，选用 0.5–1.2 米、外观接近参考集且少云的灾前和灾后光学影像。多云地区可考虑雷达。",
              "yellow": "允许登记。请优先人工复核受影响区域，结合原始影像解读统计。",
              "green": "可以登记，结合灾前、灾后影像复核模型输出。"}[status]
    return {"status": status, "dates": dates, "images": images, "reasons": reasons or ["灾前、灾后影像三项检查均为绿灯。"],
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


def backfill_health(case: RegisteredCase) -> dict:
    """Populate an older, verified registration without changing its original record."""
    from ddagent.product.cases import _local_path

    existing = read_health(case)
    if existing is not None:
        return existing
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
