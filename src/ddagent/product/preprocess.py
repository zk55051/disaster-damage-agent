"""Prepare a co-registered optical pair and record its original and working grids."""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

import numpy as np
import rasterio
from PIL import Image
from rasterio import Affine
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile
from rasterio.warp import transform
from scipy import fft, ndimage

from ddagent.hashing import sha256_bytes, sha256_file_uncached
from ddagent.product.health import describe_rgb

if TYPE_CHECKING:
    from ddagent.product.cases import RegisteredCase

MAX_IMAGE_BYTES = 256 * 1024 * 1024
MAX_EDGE = 8192
WORK_EDGE = 4096
VALID_MASK = "preprocess_valid.png"


@dataclass
class _Image:
    rgb: np.ndarray  # channels, rows, columns
    valid: np.ndarray
    grid: dict
    meta: dict
    original: bytes | None
    suffix: str


def _lonlat(crs, affine, columns, rows):
    points = [affine * (x, y) for x, y in zip(columns, rows, strict=True)]
    lon, lat = transform(crs, "EPSG:4326", *zip(*points, strict=True))
    if not all(math.isfinite(x) and -180 <= x <= 180 for x in lon) or not all(
        math.isfinite(y) and -90 <= y <= 90 for y in lat
    ):
        raise ValueError("影像坐标超出 WGS84 可转换范围")
    return [[x, y] for x, y in zip(lon, lat, strict=True)]


def _grid(width, height, crs, affine):
    return {
        "width": width, "height": height, "crs": crs.to_string() if crs else None,
        "affine": list(affine[:6]),
        "corners_wgs84": _lonlat(crs, affine, [0, width, width, 0], [0, 0, height, height]) if crs else None,
    }


def _same_pixel_grid(before: dict, after: dict) -> bool:
    if any(before[k] != after[k] for k in ("width", "height", "crs")):
        return False
    # In projected units, GeoTIFF serialization can differ at the last decimal place.
    # Measure the resulting displacement across the whole footprint in reference pixels.
    relative = ~Affine(*before["affine"]) * Affine(*after["affine"])
    w, h = before["width"], before["height"]
    return all(math.dist(relative * corner, corner) <= 1e-6 for corner in ((0, 0), (w, 0), (w, h), (0, h)))


def pixel_to_wgs84(receipt: dict, col: float, row: float) -> tuple[float, float] | None:
    """Return (longitude, latitude) for a working-grid pixel center, including crop and scaling."""
    grid = receipt["working_grid"]
    if not grid["crs"]:
        return None
    if not (0 <= col < grid["width"] and 0 <= row < grid["height"]):
        raise ValueError("像元坐标超出工作网格")
    return tuple(_lonlat(grid["crs"], Affine(*grid["affine"]), [col + .5], [row + .5])[0])


def _gsd(ds):
    if not ds.crs:
        return None
    affine = ds.transform
    if ds.crs.is_projected:
        return math.sqrt(abs(affine.determinant)) * ds.crs.linear_units_factor[1]
    x, y = ds.width / 2, ds.height / 2
    center, right, lower = _lonlat(ds.crs, affine, [x, x + 1, x], [y, y, y + 1])
    # WGS84 ellipsoid radii at scene center convert the local geographic pixel area to m².
    latitude = math.radians(center[1])
    e2 = 6.6943799901413165e-3
    norm = 1 - e2 * math.sin(latitude) ** 2
    east = 6378137 * math.cos(latitude) / math.sqrt(norm)
    north = 6378137 * (1 - e2) / norm ** 1.5
    vectors = [(east * math.radians((p[0] - center[0] + 180) % 360 - 180),
                north * math.radians(p[1] - center[1])) for p in (right, lower)]
    (ex, nx), (ey, ny) = vectors
    return math.sqrt(abs(ex * ny - ey * nx))


def _rgb_and_valid(ds):
    height, width = ds.height, ds.width
    dtype = np.dtype(ds.dtypes[0])
    colors = [v.name for v in ds.colorinterp]
    if not (3 <= ds.count <= 32 and dtype in (np.dtype("uint16"), np.dtype("uint8"))
            and len(set(ds.dtypes)) == 1 and (colors[:3] == ["red", "green", "blue"] or
            (colors[0] in {"gray", "undefined"} and colors[1:3] == ["undefined", "undefined"]))):
        raise ValueError("仅支持包含三个可见光波段的 8/16 位 RGB 或多波段影像")
    rgb = ds.read((1, 2, 3))
    if "alpha" in colors:
        alpha = colors.index("alpha") + 1
        for start in range(0, height, 256):
            if np.any(ds.read(alpha, window=((start, min(start + 256, height)), (0, width))) != np.iinfo(dtype).max):
                raise ValueError("影像的 Alpha 必须全不透明")
    black = (rgb[0] == 0) & (rgb[1] == 0) & (rgb[2] == 0)
    boundary = np.zeros_like(black)
    boundary[[0, -1], :] = black[[0, -1], :]
    boundary[:, [0, -1]] = black[:, [0, -1]]
    if boundary.any():
        valid = ~ndimage.binary_propagation(boundary, mask=black)
    else:
        valid = np.ones_like(black)
    del black, boundary
    for band in (1, 2, 3):
        valid &= ds.read_masks(band) != 0
    if not valid.any():
        raise ValueError("影像没有可用于体检的有效 RGB 像元")
    stretch = []
    if dtype == np.dtype("uint16") or ds.count > 3 and "alpha" not in colors:
        converted = np.empty(rgb.shape, np.uint8)
        all_valid = bool(valid.all())
        for i, band in enumerate(rgb):
            lo, hi = np.percentile(band if all_valid else band[valid], (2, 98))
            stretch.append([float(lo), float(hi)])
            scale = 255.0 / (hi - lo) if hi > lo else 0.0
            for start in range(0, height, 256):
                sl = slice(start, start + 256)
                converted[i, sl] = np.rint(np.clip((band[sl].astype(np.float32) - lo) * scale, 0, 255))
        rgb = converted
    rgb[:, ~valid] = 0
    return rgb, valid, stretch


def _decode(stream, name):
    from ddagent.product.cases import _suffix

    ext = _suffix(name)
    raw = stream.read(MAX_IMAGE_BYTES + 1)
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("单幅影像须大于 0 且不超过 256 MiB")
    png = ext == ".png"
    if png and (not raw.startswith(b"\x89PNG\r\n\x1a\n") or raw[24:26] not in
                (b"\x08\x02", b"\x08\x06", b"\x10\x02", b"\x10\x06")):
        raise ValueError("PNG 扩展名、编码或 RGB 波段不符")
    if not png and raw[:4] not in (b"II*\x00", b"MM\x00*"):
        raise ValueError("GeoTIFF 扩展名或文件签名不符")
    try:
        with (warnings.catch_warnings(), rasterio.Env(GDAL_PAM_ENABLED="NO", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                                                     GDAL_NUM_THREADS="1"),
              MemoryFile(raw, ext=ext) as memory):
            warnings.simplefilter("ignore", NotGeoreferencedWarning)
            with memory.open(driver="PNG" if png else "GTiff") as ds:
                if (not 1 <= min(ds.shape) <= max(ds.shape) <= MAX_EDGE or
                        any(max(block) > MAX_EDGE for block in ds.block_shapes)):
                    raise ValueError("图像尺寸须介于 1 至 8192 像元之间")
                if (ds.subdatasets or ds.gcps[0] or ds.rpcs is not None or ds.transform.is_degenerate
                        or not all(math.isfinite(v) for v in ds.transform)):
                    raise ValueError("需使用单幅有效的仿射网格")
                rgb, valid, stretch = _rgb_and_valid(ds)
                grid = _grid(ds.width, ds.height, ds.crs, ds.transform)
                meta = {"sha256": sha256_bytes(raw), "bytes": len(raw), "bands": ds.count,
                        "dtype": ds.dtypes[0], "geotiff_gsd_m": _gsd(ds), "stretch_percentiles": stretch,
                        "valid_pixels": int(valid.sum()), "nodata": ds.nodata, "original_grid": grid}
                keep = not stretch and (ds.count == 3 or png and ds.count == 4)
        if png:
            with Image.open(BytesIO(raw)) as image:
                if image.is_animated:
                    raise ValueError("仅支持单帧 PNG")
                image.verify()
    except (rasterio.errors.RasterioError, OSError, SyntaxError) as exc:
        raise ValueError("影像无法完整解码或转换坐标") from exc
    return _Image(rgb, valid, grid, meta, raw if keep else None, ext)


def _phase(before, after, valid):
    """One native-resolution window. Peak displacement moves the post image onto the pre image."""
    window = np.outer(np.hanning(valid.shape[0]), np.hanning(valid.shape[1])).astype("float32")
    interior = ndimage.binary_erosion(valid)
    if interior.sum() < 64:
        return None
    spectra = []
    for rgb in (before, after):
        gray = np.mean(rgb, axis=0, dtype=np.float32)
        edges = np.hypot(ndimage.sobel(gray, 0), ndimage.sobel(gray, 1))
        if edges[interior].std() < .1:
            return None
        edges -= edges[interior].mean()
        spectra.append(fft.rfft2(edges * interior * window))
    cross = spectra[0] * spectra[1].conj()
    correlation = fft.irfft2(cross / np.maximum(np.abs(cross), 1e-10), s=valid.shape)
    peak = np.unravel_index(int(correlation.argmax()), valid.shape)
    dy, dx = (int(i - size if i > size // 2 else i) for i, size in zip(peak, valid.shape, strict=True))
    strength = float((correlation[peak] - correlation.mean()) / max(float(correlation.std()), 1e-8))
    return dx, dy, strength


def _registration(pre, post):
    h, w = pre.valid.shape
    nh, nw = min(h, 512), min(w, 512)
    votes = []
    windows = {((h - nh) // 2, (w - nw) // 2), (0, 0), (h - nh, w - nw), (h - nh, 0), (0, w - nw)}
    for y, x in sorted(windows):
        region = np.s_[y:y + nh, x:x + nw]
        vote = _phase(pre.rgb[:, region[0], region[1]], post.rgb[:, region[0], region[1]],
                      pre.valid[region] & post.valid[region])
        if vote:
            votes.append(vote)
    strong = [v for v in votes if v[2] >= 7]
    dx = dy = 0
    status, reason = "yellow", "有效纹理不足以可靠估计位移，请复核双期套合情况。"
    if strong:
        best = max(strong, key=lambda v: (sum(math.dist(v[:2], p[:2]) <= 2 for p in strong), v[2]))
        consistent = sum(math.dist(best[:2], p[:2]) <= 2 for p in strong)
        dx, dy = best[:2]
        shift = math.hypot(dx, dy)
        if consistent * 2 <= len(strong):
            status, reason = "red", "双期局部位移相互矛盾，可能未套合或不属于同一区域。"
        elif shift <= 2:
            status, reason = "green", "双期有效纹理的配准偏移不超过 2 像元。"
        elif shift <= 10:
            status, reason = "yellow", "双期存在平移偏差，已按整像元对齐；请复核影像边缘。"
        else:
            status, reason = "red", "双期影像未套合或非同一区域，可靠位移超过 10 像元。"
    elif votes and min(h, w) >= 64:
        status, reason = "red", "双期纹理充足但无显著相关峰，影像可能未套合或非同一区域。"
    return {"status": status, "reason": reason, "dx_px": dx, "dy_px": dy, "shift_px": math.hypot(dx, dy),
            "applied": bool(strong and status == "yellow"), "units": "source_pixels",
            "peak_sigma": max((v[2] for v in votes), default=None), "usable_windows": len(votes)}


def _translate(array, dx, dy):
    h, w = array.shape[-2:]
    moved = np.zeros_like(array)
    moved[..., max(dy, 0):h + min(0, dy), max(dx, 0):w + min(0, dx)] = (
        array[..., max(-dy, 0):h - max(0, dy), max(-dx, 0):w - max(0, dx)])
    return moved


def read_valid_mask(case: RegisteredCase, receipt: dict | None = None) -> np.ndarray | None:
    """Read the private, fingerprinted common working footprint. Legacy or all-valid pairs have none."""
    from ddagent.product.cases import _local_path
    from ddagent.product.health import read_preprocess

    receipt = read_preprocess(case) if receipt is None else receipt
    if not receipt or not (digest := receipt["valid_footprint"]["mask_sha256"]):
        return None
    path = _local_path(case.public_root.parent / VALID_MASK)
    if sha256_file_uncached(path) != digest:
        raise ValueError("案例共同有效域掩膜哈希不一致")
    with Image.open(path) as mask:
        size = (receipt["working_grid"]["width"], receipt["working_grid"]["height"])
        if mask.size != size:
            raise ValueError("案例共同有效域掩膜的工作网格不一致")
        return np.asarray(mask, dtype=bool)


def preprocess_pair(pre: BinaryIO, pre_name: str, post: BinaryIO, post_name: str, images: Path,
                    gsd: float | None, *, private_dir: Path | None = None) -> tuple[str, str, dict, dict, dict]:
    """Write only two public work images. The caller publishes the receipt together with its case."""
    from ddagent.product.cases import _write_new

    before, after = _decode(pre, pre_name), _decode(post, post_name)
    if not _same_pixel_grid(before.grid, after.grid):
        raise ValueError("两期影像尺寸、CRS 或仿射网格不一致")
    source = before.meta["geotiff_gsd_m"] if gsd is None else gsd
    if type(source) not in (int, float) or not math.isfinite(source) or source <= 0:
        raise ValueError("请补充或确认地面分辨率 GSD（正数，米/像元）；GeoTIFF 可自动带出。")
    # Health tiles the native pixels internally so smoothing cannot hide fine roof/cloud texture.
    observations = [describe_rgb(image.rgb, valid_mask=image.valid) for image in (before, after)]
    reg = _registration(before, after)
    if reg["applied"]:
        after.rgb = _translate(after.rgb, reg["dx_px"], reg["dy_px"])
        after.valid = _translate(after.valid, reg["dx_px"], reg["dy_px"])
    valid = before.valid & after.valid
    if not valid.any():
        raise ValueError("两期影像没有共同有效覆盖范围")
    cols, rows = np.flatnonzero(valid.any(axis=0)), np.flatnonzero(valid.any(axis=1))
    x, y = int(cols[0]), int(rows[0])
    w, h = int(cols[-1] - x + 1), int(rows[-1] - y + 1)
    edge_factor = max(w, h) / WORK_EDGE
    # Never turn a usable building-scale pair into a red intake simply because it is large.
    # DORA's sliding-window predictor can process the remaining large working grid.
    if source <= 2:
        edge_factor = min(edge_factor, 2 / source)
    factor = max(.8 / source if .05 <= source < .4 else 1.0, edge_factor)
    ow, oh = max(1, math.floor(w / factor + 1e-9)), max(1, math.floor(h / factor + 1e-9))
    sx, sy = min(w / ow, factor), min(h / oh, factor)
    affine = Affine(*before.grid["affine"]) * Affine.translation(x, y) * Affine.scale(sx, sy)
    crs = rasterio.CRS.from_string(before.grid["crs"]) if before.grid["crs"] else None
    working = _grid(ow, oh, crs, affine)
    box = (0., 0., min(w, ow * sx), min(h, oh * sy))
    cropped = valid[y:y + h, x:x + w]
    full = bool(cropped.all())
    mask = Image.fromarray(cropped.astype("uint8") * 255)
    coverage = np.asarray(mask.resize((ow, oh), Image.Resampling.BOX, box=box)) if factor > 1 else None
    work_valid = coverage == 255 if coverage is not None else cropped
    if not work_valid.any():
        raise ValueError("重采样后没有完整的共同有效像元")
    footprint = {"pixels": int(work_valid.sum()), "total": int(ow * oh), "mask_sha256": None}
    if not work_valid.all():
        side = BytesIO()
        Image.fromarray(work_valid).save(side, format="PNG")
        footprint["mask_sha256"] = sha256_bytes(side.getvalue())
        # CaseRegistry supplies its private staging directory. Standalone callers use the image directory's parent.
        _write_new((private_dir or images.parent) / VALID_MASK, side.getvalue())
    leaves = []
    for role, image in (("pre", before), ("post", after)):
        passthrough = (image.original is not None and (h, w) == valid.shape and factor == 1
                       and full and not (role == "post" and reg["applied"]))
        if passthrough:
            leaf = role + image.suffix
            _write_new(images / leaf, image.original)
        else:
            rgb = image.rgb[:, y:y + h, x:x + w]
            if not full:
                rgb[:, ~cropped] = 0
            if factor > 1:
                rgb = np.stack([np.asarray(Image.fromarray(band).resize((ow, oh), Image.Resampling.LANCZOS, box=box))
                                for band in rgb])
            if not work_valid.all():
                rgb[:, ~work_valid] = 0
            leaf = role + (".tif" if crs else ".png")
            if crs:
                with rasterio.open(images / leaf, "w", driver="GTiff", count=3, width=ow, height=oh, dtype="uint8",
                                   transform=affine, crs=crs, photometric="RGB", compress="deflate") as dst:
                    dst.write(rgb)
            else:
                Image.fromarray(np.moveaxis(rgb, 0, -1)).save(images / leaf, format="PNG")
        leaves.append(leaf)
    receipt = {"schema": "optical-preprocess-v1", "source_gsd_m": source, "gsd_source": "geotiff" if gsd is None else "declared",
               "working_gsd_m": source * math.sqrt(sx * sy), "resampled": factor > 1,
               "resampling": {"method": "Lanczos" if factor > 1 else "none", "factor_x": sx, "factor_y": sy,
                              "crop_origin": [x, y], "crop_size": [w, h]},
               "original_grid": before.grid, "working_grid": working,
               "inputs": {"pre": before.meta, "post": after.meta}, "valid_footprint": footprint, "registration": reg}
    return leaves[0], leaves[1], observations[0], observations[1], receipt
