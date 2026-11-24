"""CPU compatibility copies from DORA 0463254 (Apache-2.0).

Copyright 2026 The DORA Authors. Apache-2.0; see third_party/DORA/LICENSE.
Function-level source
lines below refer to that fixed commit. Adaptations: context-local output
directory/suppression instead of process-global TEMP_DIR; PIL/rasterio image
reader instead of skimage (no extra default dependency); closed PIL handles;
safe session-output path checks and opt-in fault suppression.
Tool computations, envelopes, naming and nullable outputs are unchanged.
"""

import functools
import hashlib
import inspect
import json
import logging
import math
import os
import os.path
import re
import warnings
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Dict, List, Optional  # noqa: UP035

import geopandas as gpd
import numpy as np
import rasterio
from affine import Affine
from PIL import Image
from rasterio import features
from shapely.geometry import shape

OUTPUT_DIR: ContextVar[Path] = ContextVar("fake_output_dir")
SUPPRESS_OUTPUT: ContextVar[bool] = ContextVar("fake_suppress_output", default=False)
GEO_DEPS_OK = RASTERIO_OK = True
ListInt = list[int]
OptListInt = list[int] | None
logger = logging.getLogger(__name__)


def _safe_output(path: Path) -> None:
    if path.is_symlink() or not path.resolve().is_relative_to(OUTPUT_DIR.get().resolve()):
        raise ValueError("fake output path escapes session directory")


def imread(path):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(path) as src:
            data = src.read()
            return data[0] if src.count == 1 else data.transpose(1, 2, 0)


# Source: dora/tools/_common.py L82–L88; Apache-2.0.
def short_name(*parts: str, suffix: str = ".geojson", max_len: int = 50) -> str:
    """Readable, collision-free output filename built from ``parts`` (truncated + md5 suffix)."""
    base = "_".join([p for p in parts if p])
    base = base.replace(os.sep, "_").replace("\\", "_").replace("/", "_")
    h = hashlib.md5(base.encode("utf-8")).hexdigest()[:6]
    head = base[: max_len - (1 + len(h) + len(suffix))].rstrip("_")
    return f"{head}_{h}{suffix}"


_short_name = short_name  # Same alias as fixed analysis.py's _common import.


# Source: dora/tools/analysis.py L139–L149; Apache-2.0.
def _stub_result(tool: str, **inputs: Any) -> dict[str, Any]:
    """Structured error result returned when a tool fails."""
    result = {
        "tool": tool,
        "status": "stub",
        "note": "Replace this stub with a real model backend.",
        "inputs": inputs,
    }
    if "error" in inputs:
        result["error"] = inputs["error"]
    return result


# Source: dora/tools/analysis.py L152–L198; Apache-2.0.
def _tool_guard(tool_name: str):
    def decorator(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
            except FileNotFoundError:
                # Missing input file → return graceful empty result instead of stub
                try:
                    bound = sig.bind_partial(*args, **kwargs)
                    inputs = dict(bound.arguments)
                except Exception:
                    inputs = {}
                empty = {"tool": tool_name, "note": "No input data available; returning empty result."}
                # Add tool-specific empty fields
                if "clip" in tool_name:
                    empty.update({"clip_path": None, "input_count": 0, "output_count": 0})
                elif "intersect" in tool_name:
                    empty.update({"intersection_count": 0, "intersecting_a_count": 0, "intersecting_b_count": 0,
                                  "intersection_area_m2": 0.0, "intersection_path": None})
                elif "nearest" in tool_name:
                    empty.update({"pair_count": 0, "table_path": None, "links_geojson": None})
                elif "filter" in tool_name:
                    empty.update({"original_count": 0, "filtered_count": 0, "removed_count": 0})
                elif "connected" in tool_name:
                    empty.update({"count": 0, "vector_path": None})
                else:
                    empty.update({"count": 0})
                empty.update(inputs)
                return json.dumps(empty, ensure_ascii=False)
            except Exception as e:
                try:
                    bound = sig.bind_partial(*args, **kwargs)
                    inputs = dict(bound.arguments)
                except Exception:
                    inputs = {}
                return json.dumps(_stub_result(tool_name, error=str(e), **inputs), ensure_ascii=False)

            if isinstance(result, str):
                return result
            return json.dumps(result, ensure_ascii=False)

        return wrapper

    return decorator


# Source: dora/tools/analysis.py L116–L136; Apache-2.0.
def _connected_components(binary: np.ndarray) -> tuple[np.ndarray, int]:
    """4-connected component labelling."""
    h, w = binary.shape
    labels = np.zeros_like(binary, dtype=np.int32)
    label = 0
    directions = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    for i in range(h):
        for j in range(w):
            if binary[i, j] == 0 or labels[i, j] != 0:
                continue
            label += 1
            stack = [(i, j)]
            labels[i, j] = label
            while stack:
                x, y = stack.pop()
                for dx, dy in directions:
                    nx_, ny = x + dx, y + dy
                    if 0 <= nx_ < h and 0 <= ny < w and binary[nx_, ny] == 1 and labels[nx_, ny] == 0:
                        labels[nx_, ny] = label
                        stack.append((nx_, ny))
    return labels, label


# Source: dora/tools/analysis.py L201–L210; Apache-2.0.
def _require_geo_deps(tool: str):
    """Raise a clear error if the vector/raster stack is not installed."""
    if not GEO_DEPS_OK:
        raise RuntimeError(
            f"{tool}: geopandas is not installed (pip install geopandas)"
        )
    if not RASTERIO_OK:
        raise RuntimeError(
            f"{tool}: rasterio is not installed (pip install rasterio)"
        )


# Source: dora/tools/analysis.py L220–L269; Apache-2.0.
def _vectorize_mask_to_gdf(mask: np.ndarray, classes: ListInt, pixel_size_m: float = None, transform=None, crs=None):
    """
    Vectorize a mask into a GeoDataFrame with rasterio.features.shapes.

    Parameters
    ----------
    transform : affine.Affine, optional
        Geo-transform read from a GeoTIFF.  When *None* an identity
        transform is used (pixel-coordinate space).
    crs : rasterio.crs.CRS | pyproj.CRS | None, optional
        Coordinate reference system.  Passed through to the resulting
        GeoDataFrame.
    """
    _require_geo_deps("ras.vectorize")

    target = np.isin(mask, classes).astype(np.uint8)
    if target.sum() == 0:
        return gpd.GeoDataFrame(
            columns=["id", "class", "pixel_count", "area_m2", "geometry"], geometry="geometry", crs=crs
        )

    if transform is None:
        transform = Affine.translation(0, 0) * Affine.scale(1, 1)

    records = []
    for idx, (geom, value) in enumerate(features.shapes(mask.astype(np.int32), mask=target, transform=transform)):
        geom_obj = shape(geom)
        crs_area = geom_obj.area
        if transform is not None and transform != Affine.identity():
            # Area is already in CRS units (e.g., m² for UTM projections)
            area_m2 = round(crs_area, 2)
            pixel_count = int(round(crs_area / abs(transform.a * transform.e)))
        else:
            pixel_count = int(round(crs_area))
            area_m2 = round(pixel_count * (pixel_size_m**2), 2) if pixel_size_m else None
        records.append(
            {
                "id": idx + 1,
                "class": int(value),
                "pixel_count": pixel_count,
                "area_m2": float(area_m2) if area_m2 is not None else 0,
                "pixel_size_m": float(pixel_size_m) if pixel_size_m is not None else None,
                "geometry": geom_obj,
            }
        )

    gdf = gpd.GeoDataFrame(records, geometry="geometry", crs=crs)
    if crs is not None and _measure_in_utm(gdf.crs):   # areas in m², not in degrees or Mercator units
        gdf["area_m2"] = gdf.to_crs(gdf.estimate_utm_crs()).geometry.area.round(2).astype(float).values
    return gdf


# Source: dora/tools/analysis.py L272–L311; Apache-2.0.
def _save_gdf(gdf, filename: str, *key_parts: str) -> str:
    """Save a GeoDataFrame with a unique filename.

    If *key_parts* are supplied they are hashed into the filename;
    otherwise the gdf length + column signature is used.
    """
    p = Path(filename)
    stem, ext = p.stem, p.suffix or ".geojson"
    if key_parts:
        raw = "|".join(str(k) for k in key_parts)
    else:
        raw = f"{len(gdf)}|{'|'.join(gdf.columns.tolist())}"
    h = hashlib.md5(raw.encode("utf-8")).hexdigest()[:6]
    out_path = OUTPUT_DIR.get() / f"{stem}_{h}{ext}"
    _safe_output(out_path)
    if SUPPRESS_OUTPUT.get():
        return str(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # If CRS is unknown, write GeoJSON without a CRS field.
    if getattr(gdf, "crs", None) is None:
        data = json.loads(gdf.to_json())
        data.pop("crs", None)
        out_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return str(out_path)

    # 1) prefer pyogrio
    try:
        gdf.to_file(out_path, driver="GeoJSON", engine="pyogrio")
        return str(out_path)
    except Exception:
        pass

    # 2) fallback: fiona (force the GeoJSON driver to read-write)
    try:
        import fiona
        fiona.supported_drivers["GeoJSON"] = "rw"
        gdf.to_file(out_path, driver="GeoJSON", engine="fiona")
        return str(out_path)
    except Exception:
        # 3) last resort: write the JSON text directly (no GDAL/Fiona)
        out_path.write_text(gdf.to_json(), encoding="utf-8")
        return str(out_path)


# Source: dora/tools/analysis.py L354–L366; Apache-2.0.
def _read_vector_no_default_crs(vector_path: str):
    if vector_path is None or not os.path.exists(str(vector_path)):
        return gpd.GeoDataFrame(geometry=[])
    gdf = gpd.read_file(vector_path)
    if vector_path.lower().endswith(".geojson"):
        try:
            with open(vector_path, encoding="utf-8") as f:
                data = json.load(f)
            if "crs" not in data:
                gdf = gdf.set_crs(None, allow_override=True)
        except Exception:
            pass
    return gdf


# Source: dora/tools/analysis.py L1597–L1662; Apache-2.0.
@_tool_guard("ras.vectorize")
def ras_vectorize(mask_path: str, classes: ListInt, pixel_size_m: float = None) -> str:
    if mask_path is None or not os.path.exists(str(mask_path)):
        return {
            "tool": "ras.vectorize",
            "vector_path": None,
            "count": 0,
            "total_pixels": 0,
            "total_area_m2": None,
            "note": "No raster data available; zero features extracted."
        }

    class_str = "_".join([str(cls) for cls in classes])

    # Try rasterio first to preserve CRS / geo-transform from GeoTIFF;
    # fall back to skimage.imread for plain images (PNG, JPEG, etc.).
    geo_transform = None
    geo_crs = None
    mask_data = None
    try:
        import rasterio as rio

        with rio.open(mask_path) as src:
            if src.crs is not None:
                geo_crs = src.crs
                geo_transform = src.transform
            mask_data = src.read(1)  # first band as 2-D array
    except Exception:
        pass

    if mask_data is None:
        try:
            mask_data = imread(mask_path)
        except Exception:
            try:
                from PIL import Image
                with Image.open(mask_path) as image:
                    mask_data = np.array(image)
            except Exception:
                import tifffile
                mask_data = tifffile.imread(mask_path)

    gdf = _vectorize_mask_to_gdf(mask_data, classes, pixel_size_m, transform=geo_transform, crs=geo_crs)
    # Ensure geometry column even when gdf is empty, so downstream tools don't crash
    if len(gdf) == 0:
        import geopandas as gpd
        gdf = gpd.GeoDataFrame({'geometry': [], 'class': [], 'pixel_count': [], 'area_m2': []},
                               geometry='geometry')

    # Handle both .png and .tif extensions
    base_name = os.path.basename(mask_path)
    for ext in (".png", ".tif", ".tiff", ".jpg", ".jpeg"):
        if base_name.lower().endswith(ext):
            base_name = base_name[:-len(ext)]
            break
    vector_path = _save_gdf(gdf, f"{base_name}_class_{class_str}.geojson")

    total_pixels = int(gdf["pixel_count"].sum()) if len(gdf) else 0
    total_area = float(gdf["area_m2"].sum()) if "area_m2" in gdf and gdf["area_m2"].notna().any() else None

    result = {
        "tool": "ras.vectorize",
        "vector_path": vector_path,
        "count": int(len(gdf)),
        "total_pixels": total_pixels,
        "total_area_m2": total_area
    }
    return result


# Source: dora/tools/analysis.py L1912–L1950; Apache-2.0.
@_tool_guard("vec.connected_components")
def vec_connected_components(vector_path: str) -> str:
    if vector_path is None or not os.path.exists(str(vector_path)):
        return {
            "tool": "vec.connected_components",
            "count": 0,
            "vector_path": vector_path,
            "mode": "vector",
            "note": "No input vector available; zero components."
        }
    vector_error = None
    if GEO_DEPS_OK:
        try:
            gdf = gpd.read_file(vector_path)
            return {
                "tool": "vec.connected_components",
                "count": int(len(gdf)),
                "vector_path": vector_path,
                "mode": "vector",
            }
        except Exception as exc:
            vector_error = str(exc)
    else:
        vector_error = "geopandas/rasterio not available"

    mask = imread(vector_path)
    if mask.ndim == 3:
        mask = np.any(mask != 0, axis=2).astype(np.uint8)
    else:
        mask = (mask != 0).astype(np.uint8)
    _, count = _connected_components(mask)
    result = {
        "tool": "vec.connected_components",
        "count": int(count),
        "mask_path": vector_path,
        "mode": "raster",
    }
    if vector_error:
        result["vector_error"] = vector_error
    return result


# Source: dora/tools/analysis.py L1956–L1967; Apache-2.0.
def _measure_in_utm(crs):
    """Whether a layer in ``crs`` is measured in its UTM zone instead of its own units: geographic
    layers, and Mercator layers (e.g. EPSG:3857), whose metres are 1/cos(latitude) too long."""
    if crs is None:
        return False
    if crs.is_geographic:
        return True
    try:
        method = crs.coordinate_operation.method_name.lower()
    except Exception:
        return False
    return "mercator" in method and "transverse" not in method


# Source: dora/tools/analysis.py L1970–L1980; Apache-2.0.
def _metric_frame(gdf, pixel_size_m=None):
    """(layer, metres per coordinate unit) for measuring a vector layer.

    Pixel-space layers (no CRS) are scaled by ``pixel_size_m``; projected layers are measured in
    their own units (metres for UTM), ignoring ``pixel_size_m``; geographic and Mercator layers
    are projected to their UTM zone first."""
    if gdf.crs is None:
        return gdf, (float(pixel_size_m) if pixel_size_m is not None else None)
    if _measure_in_utm(gdf.crs):
        return gdf.to_crs(gdf.estimate_utm_crs()), 1.0
    return gdf, float(gdf.crs.axis_info[0].unit_conversion_factor or 1.0)


# Source: dora/tools/analysis.py L1983–L2014; Apache-2.0.
def _merge_overlapping(gdf):
    """Merge polygon features of one layer that overlap each other (e.g. per-feature buffers), so an
    intersection with them is not counted or measured twice. Features that only touch are kept apart.
    A merged feature keeps the attributes of its largest member."""
    import pandas as pd
    import shapely

    if len(gdf) < 2 or not gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        return gdf
    geoms = list(gdf.geometry)
    parent = list(range(len(geoms)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    left, right = gdf.sindex.query(gdf.geometry, predicate="intersects")
    for i, j in zip(left, right, strict=False):
        if i < j and geoms[i].intersection(geoms[j]).area > 0:
            parent[root(i)] = root(j)
    groups = {}
    for i in range(len(geoms)):
        groups.setdefault(root(i), []).append(i)
    if len(groups) == len(geoms):
        return gdf
    members = sorted(groups.values())
    attrs = gdf.drop(columns=gdf.geometry.name)
    rows = [attrs.iloc[max(m, key=lambda i: geoms[i].area)] for m in members]
    merged = [shapely.union_all([geoms[i] for i in m]) if len(m) > 1 else geoms[m[0]] for m in members]
    return gpd.GeoDataFrame(pd.DataFrame(rows).reset_index(drop=True), geometry=merged, crs=gdf.crs)


# Source: dora/tools/analysis.py L2057–L2067; 0463254, Apache-2.0.
def normalize_intersection_geometry(gdf):
    """Expose DORA's nested normalization for independent Post-Guard verification."""
    if len(gdf) == 0 or 'geometry' not in gdf.columns:
        return gdf
    types = gdf.geometry.geom_type.unique()
    if len(types) > 1:
        try:
            gdf = gdf.explode(ignore_index=True)
        except Exception:
            pass
    return gdf


# Source: dora/tools/analysis.py L2037–L2156; Apache-2.0.
@_tool_guard("vec.intersect")
def vec_intersect(vector_a_path: str, vector_b_path: str, pixel_size_m: float = None) -> str:
    """
    Vector intersection (pixel space first): reports area_px2 and area_m2 (when the pixel size is known).
    """
    _require_geo_deps("vec.intersect")
    gdf_a = _read_vector_no_default_crs(vector_a_path)
    gdf_b = _read_vector_no_default_crs(vector_b_path)

    # Warn when one input has CRS and the other does not -- this typically
    # means coordinates live in incompatible spaces and the intersection
    # will be empty.
    if (gdf_a.crs is None) != (gdf_b.crs is None):
        logger.warning(
            "vec.intersect: CRS mismatch -- gdf_a.crs=%s, gdf_b.crs=%s. "
            "Results may be empty due to coordinate space incompatibility.",
            gdf_a.crs,
            gdf_b.crs,
        )

    # Normalize mixed geometry types (MultiPolygon/Polygon -> explode; etc)
    # to avoid "df1 contains mixed geometry types" error from gpd.overlay
    def _normalize_geom(gdf):
        if len(gdf) == 0 or 'geometry' not in gdf.columns:
            return gdf
        types = gdf.geometry.geom_type.unique()
        if len(types) > 1:
            try:
                gdf = gdf.explode(ignore_index=True)
            except Exception:
                pass
        return gdf

    gdf_a = _normalize_geom(gdf_a)
    gdf_b = _normalize_geom(gdf_b)

    # CRS may be unreliable (pixel-space data can be read as EPSG:4326), so do not rely on it
    # If both layers carry different CRSs, still reproject to a common one
    if gdf_a.empty or gdf_b.empty or 'geometry' not in gdf_a.columns or 'geometry' not in gdf_b.columns:
        out_name = short_name(Path(vector_a_path or "a").stem, Path(vector_b_path or "b").stem, "intersection")
        out_path = _save_gdf(gpd.GeoDataFrame(geometry=[]), out_name)
        return {
            "tool": "vec.intersect",
            "intersection_count": 0,
            "intersecting_a_count": 0,
            "intersecting_b_count": 0,
            "intersection_area_px2": 0.0,
            "intersection_area_m2": 0.0 if pixel_size_m is not None else None,
            "pixel_size_m": float(pixel_size_m) if pixel_size_m is not None else None,
            "intersection_path": out_path,
            "note": "One or both inputs are empty or have no geometry."
        }

    # If both layers carry different CRSs, reproject to a common one
    if gdf_a.crs and gdf_b.crs and gdf_a.crs != gdf_b.crs:
        gdf_b = gdf_b.to_crs(gdf_a.crs)

    gdf_a = _merge_overlapping(gdf_a).reset_index(drop=True)
    gdf_b = _merge_overlapping(gdf_b).reset_index(drop=True)
    gdf_a["_a_feature"] = range(len(gdf_a))
    gdf_b["_b_feature"] = range(len(gdf_b))
    inter = gpd.overlay(gdf_a, gdf_b, how="intersection", keep_geom_type=True)
    inter = inter[~inter.geometry.is_empty]
    a_hits = int(inter["_a_feature"].nunique()) if not inter.empty else 0
    b_hits = int(inter["_b_feature"].nunique()) if not inter.empty else 0
    inter = inter.drop(columns=["_a_feature", "_b_feature"], errors="ignore")
    if inter.empty:
        out_name = short_name(Path(vector_a_path).stem, Path(vector_b_path).stem, "intersection")
        out_path = _save_gdf(inter, out_name)
        return {
            "tool": "vec.intersect",
            "intersection_count": 0,
            "intersecting_a_count": 0,
            "intersecting_b_count": 0,
            "intersection_area_px2": 0.0,
            "intersection_area_m2": 0.0 if pixel_size_m is not None else None,
            "pixel_size_m": float(pixel_size_m) if pixel_size_m is not None else None,
            "intersection_path": out_path
        }

    px = None
    if pixel_size_m is not None:
        px = float(pixel_size_m)
    else:
        px_cols = [c for c in inter.columns if c.startswith("pixel_size_m")]
        for c in px_cols:
            s = inter[c].dropna()
            if len(s) > 0:
                try:
                    px = float(s.iloc[0])
                    break
                except Exception:
                    pass

    metric, scale = _metric_frame(inter, px)
    if inter.crs is None:  # pixel space
        inter["area_px2"] = inter.geometry.area.astype(float)
        inter["area_m2"] = (inter["area_px2"] * (px ** 2)).astype(float) if px is not None else None
    else:  # georeferenced: measured in metres, whatever pixel_size_m says
        inter["area_m2"] = (metric.geometry.area * scale ** 2).astype(float).values
        inter["area_px2"] = (inter["area_m2"] / px ** 2) if px else None
    inter["pixel_size_m"] = px

    out_name = short_name(Path(vector_a_path).stem, Path(vector_b_path).stem, "intersection")
    inter_path = _save_gdf(inter, out_name)

    intersection_count = int(len(inter))
    area_px2_sum = float(inter["area_px2"].sum()) if inter["area_px2"].notna().all() else None
    area_m2_sum = float(inter["area_m2"].sum()) if inter["area_m2"].notna().all() else None

    result = {
        "tool": "vec.intersect",
        "intersection_count": intersection_count,
        "intersecting_a_count": a_hits,
        "intersecting_b_count": b_hits,
        "intersection_area_px2": area_px2_sum,
        "intersection_area_m2": area_m2_sum,
        "pixel_size_m": px,
        "intersection_path": inter_path,
    }
    return result


# Source: dora/tools/analysis.py L2362–L2367; Apache-2.0.
def _buffer_metres(gdf, dist):
    """Buffer by ``dist`` layer units; a geographic or Mercator layer is buffered in metres in its UTM zone."""
    if _measure_in_utm(gdf.crs):
        utm = gdf.estimate_utm_crs()
        return gdf.to_crs(utm).geometry.buffer(dist).to_crs(gdf.crs)
    return gdf.geometry.buffer(dist)


# Source: dora/tools/analysis.py L2383–L2419; Apache-2.0.
@_tool_guard("vec.buffer")
def vec_buffer(vector_path: str, meter: float) -> str:
    _require_geo_deps("vec.buffer")
    gdf = _read_vector_no_default_crs(vector_path)
    if gdf.empty:
        return {"tool": "vec.buffer", "buffer_path": None, "vector_path": vector_path,
                "note": "Empty input; no features to buffer."}

    px_size = None
    if "pixel_size_m" in gdf.columns:
        non_null_px = gdf["pixel_size_m"].dropna()
        if len(non_null_px) > 0:
            try:
                px_size = float(non_null_px.iloc[0])
            except Exception:
                px_size = None

    buffer_dist = meter

    if px_size and gdf.crs is None:
        buffer_dist = meter / px_size  # convert meters to pixel units

    buffered = gdf.copy()
    buffered["geometry"] = _buffer_metres(gdf, buffer_dist)
    buffered["pixel_size_m"] = buffered.get("pixel_size_m", px_size)
    buffered["buffer_input_m"] = meter
    buffered["buffer_used_units"] = buffer_dist
    fname = os.path.basename(vector_path).replace(".geojson", f"_buffer_{meter}m.geojson")
    buffer_path = _save_gdf(buffered, fname)

    result = {
        "tool": "vec.buffer",
        "buffer_path": buffer_path,
        "distance_input_m": meter,
        "distance_used_units": buffer_dist,
        "input_vector": vector_path
    }
    return result


# Source: dora/tools/calculate.py L85–L111; Apache-2.0.
def ras_area(mask_path: str, pixel_size_m: float, classes: OptListInt = None) -> str:
    """
    Total area of the given classes in a mask.
    """
    try:
        try:
            mask = imread(mask_path)
        except Exception:
            with Image.open(mask_path) as image:
                mask = np.array(image)

        if classes:
            target = np.isin(mask, classes)
        else:
            target = mask > 0

        pixel_count = int(np.sum(target))
        area_m2 = pixel_count * (pixel_size_m ** 2)

        result = {
            "tool": "ras.area",
            "area_m2": float(area_m2),
            "pixel_count": pixel_count,
            "pixel_size_m": pixel_size_m
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("ras.area", error=str(e), mask_path=mask_path, pixel_size_m=pixel_size_m))


# Source: dora/tools/calculate.py L367–L379; Apache-2.0.
def calc_div(a: float, b: float) -> str:
    try:
        denom = float(b)
        ratio = float(a) / denom if denom != 0 else 0.0
        result = {
            "tool": "calc.div",
            "ratio": float(ratio),
            "a": float(a),
            "b": float(b)
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("calc.div", error=str(e), a=a, b=b))


# Source: dora/tools/perception.py L118–L121; Apache-2.0.
def _unique_name(base: str, *key_parts: str, ext: str = ".png") -> str:
    """Collision-free filename from ``base`` and the tool inputs."""
    raw = "|".join(str(p) for p in key_parts)
    return f"{base}_{hashlib.md5(raw.encode('utf-8')).hexdigest()[:6]}{ext}"


# Source: dora/tools/perception.py L98–L115; Apache-2.0.
def _save_mask(mask: np.ndarray, full_path: Path, reference_raster: str = None) -> Path:
    """Save a mask as GeoTIFF when ``reference_raster`` carries a CRS, otherwise as PNG."""
    if SUPPRESS_OUTPUT.get():
        if reference_raster:
            with rasterio.open(reference_raster) as src:
                if src.crs is not None:
                    return full_path.with_suffix(".tif")
        return full_path
    full_path.parent.mkdir(parents=True, exist_ok=True)
    if reference_raster:
        try:
            import rasterio as rio

            with rio.open(reference_raster) as src:
                if src.crs is not None:
                    tif_path = full_path.with_suffix(".tif")
                    _safe_output(tif_path)
                    with rio.open(tif_path, "w", driver="GTiff", height=mask.shape[0], width=mask.shape[1],
                                  count=1, dtype="uint8", crs=src.crs, transform=src.transform) as dst:
                        dst.write(mask.astype(np.uint8), 1)
                    return tif_path
        except Exception:
            pass
    _safe_output(full_path)
    with Image.fromarray(mask.astype(np.uint8)) as image:
        image.save(full_path)
    return full_path


# Source: dora/tools/calculate.py L197–L213; Apache-2.0.
def calc_volume(area_m2: float, depth_m: float) -> str:
    """
    Volume from area and depth.
    """
    try:
        volume_m3 = float(area_m2) * depth_m

        result = {
            "tool": "calc.volume",
            "volume_m3": float(volume_m3),
            "area_m2": float(area_m2),
            "depth_m": float(depth_m)
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("calc.volume", error=str(e),
                                       area_m2=area_m2, depth_m=depth_m))


# Source: dora/tools/calculate.py L227–L237; Apache-2.0.
def calc_add(a: float, b: float) -> str:
    try:
        result = {
            "tool": "calc.add",
            "sum": float(a) + float(b),
            "a": float(a),
            "b": float(b)
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("calc.add", error=str(e), a=a, b=b))


# Source: dora/tools/calculate.py L251–L261; Apache-2.0.
def calc_mul(a: float, b: float) -> str:
    try:
        result = {
            "tool": "calc.mul",
            "product": float(a) * float(b),
            "a": float(a),
            "b": float(b)
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("calc.mul", error=str(e), a=a, b=b))


# Source: dora/tools/calculate.py L318–L328; Apache-2.0.
def calc_sub(a: float, b: float) -> str:
    try:
        result = {
            "tool": "calc.sub",
            "difference": float(a) - float(b),
            "a": float(a),
            "b": float(b)
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("calc.sub", error=str(e), a=a, b=b))


# Source: dora/tools/calculate.py L342–L353; Apache-2.0.
def calc_diff(a: float, b: float) -> str:
    try:
        diff = abs(float(a) - float(b))
        result = {
            "tool": "calc.diff",
            "diff": float(diff),
            "a": float(a),
            "b": float(b)
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("calc.diff", error=str(e), a=a, b=b))


# Source: dora/tools/calculate.py L394–L406; Apache-2.0.
def calc_greater_than(a: float, b: float) -> str:
    try:
        result = float(a) > float(b)
        payload = {
            "tool": "calc.greater_than",
            "value": int(result),
            "result": bool(result),
            "a": float(a),
            "b": float(b)
        }
        return json.dumps(payload, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("calc.greater_than", error=str(e), a=a, b=b))


# Source: dora/tools/calculate.py L561–L580; Apache-2.0.
def logi_truck_trips(volume_m3: float, capacity_m3: float) -> str:
    """
    Number of truck trips needed to haul a volume.
    """
    try:
        if capacity_m3 <= 0:
            trips = 0
        else:
            trips = math.ceil(float(volume_m3) / float(capacity_m3))

        result = {
            "tool": "logi.truck_trips",
            "trips_required": int(trips),
            "volume_m3": float(volume_m3),
            "capacity_m3": float(capacity_m3)
        }
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result("logi.truck_trips", error=str(e),
                                       volume_m3=volume_m3, capacity_m3=capacity_m3))


ListOrDictStrAny = list[dict[str, Any]] | dict[str, Any]


# Source: dora/tools/calculate.py L36–L46; Apache-2.0.
def _nested_get(value: Any, field_path: Optional[str]) -> Any:  # noqa: UP006, UP045
    if field_path in (None, ""):
        return value

    current = value
    for part in str(field_path).split("."):
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


# Source: dora/tools/calculate.py L49–L53; Apache-2.0.
def _normalize_label(value: Any) -> Optional[str]:  # noqa: UP006, UP045
    if value is None:
        return None
    text = str(value).strip()
    return text or None


# Source: dora/tools/calculate.py L56–L66; Apache-2.0.
def _render_label_template(template: str, item: Dict[str, Any]) -> str:  # noqa: UP006, UP045
    def repl(match: re.Match[str]) -> str:
        token = match.group(1)
        value = _nested_get(item, token)
        if value is None:
            return ""
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return str(value)

    return re.sub(r"\{([\w.]+)\}", repl, template)


# Source: dora/tools/calculate.py L432–L546; Apache-2.0.
def tool_chart_data(
    values: ListOrDictStrAny,
    value_field: str,
    label_field: Optional[str] = None,  # noqa: UP006, UP045
    fallback_label_field: Optional[str] = None,  # noqa: UP006, UP045
    fallback_label_prefix: str = "",
    label_template: Optional[str] = None,  # noqa: UP006, UP045
    sort_by: Optional[str] = None,  # noqa: UP006, UP045
    descending: bool = True,
    top_k: Optional[int] = None,  # noqa: UP006, UP045
    round_digits: Optional[int] = None,  # noqa: UP006, UP045
) -> str:
    try:
        if not value_field:
            raise ValueError("tool.chart_data: value_field is required.")

        source_records: List[Dict[str, Any]] = []  # noqa: UP006, UP045
        if isinstance(values, dict):
            for key, item in values.items():
                if isinstance(item, dict):
                    normalized = dict(item)
                    normalized.setdefault("__key__", key)
                    source_records.append(normalized)
                else:
                    source_records.append({"__key__": key, value_field: item})
        elif isinstance(values, list):
            source_records = [item for item in values if isinstance(item, dict)]
        else:
            raise ValueError("tool.chart_data: values must be a list of dict records or a dict mapping labels to records.")

        extracted = []
        for idx, item in enumerate(source_records):
            raw_value = _nested_get(item, value_field)
            if raw_value is None:
                continue
            numeric_value = float(raw_value)

            label = None
            if label_template:
                label = _render_label_template(label_template, item).strip()
            if not label and label_field:
                label = _normalize_label(_nested_get(item, label_field))
            if not label and fallback_label_field:
                fallback = _normalize_label(_nested_get(item, fallback_label_field))
                if fallback is not None:
                    label = f"{fallback_label_prefix}{fallback}"
            if not label and "__key__" in item:
                label = _normalize_label(item.get("__key__"))
            if not label:
                label = f"item_{idx}"

            sort_value = idx
            if sort_by:
                raw_sort = _nested_get(item, sort_by)
                try:
                    sort_value = float(raw_sort)
                except Exception:
                    sort_value = numeric_value

            extracted.append({
                "label": label,
                "value": numeric_value,
                "sort_value": sort_value,
                "source_index": idx,
            })

        if sort_by:
            extracted.sort(key=lambda rec: rec["sort_value"], reverse=bool(descending))
        if top_k is not None:
            extracted = extracted[: max(int(top_k), 0)]

        data: Dict[str, float] = {}  # noqa: UP006, UP045
        records: List[Dict[str, Any]] = []  # noqa: UP006, UP045
        seen_labels: Dict[str, int] = {}  # noqa: UP006, UP045
        for rank, rec in enumerate(extracted, start=1):
            label = rec["label"]
            if label in seen_labels:
                seen_labels[label] += 1
                label = f"{label} ({seen_labels[label]})"
            else:
                seen_labels[label] = 1

            value = rec["value"]
            if round_digits is not None:
                value = round(value, int(round_digits))

            data[label] = value
            records.append({
                "rank": rank,
                "label": label,
                "value": value,
                "source_index": rec["source_index"],
            })

        return json.dumps({
            "tool": "tool.chart_data",
            "data": data,
            "records": records,
            "source_count": len(source_records),
            "kept_count": len(records),
            "value_field": value_field,
            "sort_by": sort_by,
            "descending": bool(descending),
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps(_stub_result(
            "tool.chart_data",
            error=str(e),
            value_field=value_field,
            label_field=label_field,
            fallback_label_field=fallback_label_field,
            sort_by=sort_by,
            top_k=top_k,
            round_digits=round_digits,
        ))


# Source: dora/tools/analysis.py L1125–L1143; Apache-2.0.
@_tool_guard("ras.count_pixels")
def ras_count_pixels(mask_path: str, classes: ListInt) -> str:
    """
    Count pixels per class.
    """
    mask = imread(mask_path)

    counts = {}
    for cls in classes:
        counts[cls] = int(np.sum(mask == cls))

    total = sum(counts.values())

    result = {
        "tool": "ras.count_pixels",
        "counts": counts,
        "total": total,
        "classes": classes
    }
    return result


# Source: dora/tools/analysis.py L2179–L2216; Apache-2.0.
@_tool_guard("vec.max_polygon")
def vec_max_polygon(vector_path: str, pixel_size_m: float = None, topk: int = 1) -> str:
    """
    Largest / top-K polygons of an existing vector layer.
    """
    _require_geo_deps("vec.max_polygon")
    gdf = _read_vector_no_default_crs(vector_path)

    if len(gdf) == 0:
        top_areas = []
        max_area = 0.0
        max_pixels = 0
    else:
        if "area_m2" not in gdf or gdf["area_m2"].isna().all():
            metric, scale = _metric_frame(gdf, pixel_size_m)
            gdf["area_m2"] = (metric.geometry.area * (scale ** 2 if scale else 1)).values

        if "pixel_count" not in gdf:
            gdf["pixel_count"] = None

        sorted_gdf = gdf.sort_values(by="area_m2", ascending=False)
        top_slice = sorted_gdf.head(topk)
        # Only select columns that actually exist to avoid KeyError on non-standard inputs
        wanted_cols = ["id", "class", "pixel_count", "area_m2"]
        avail_cols = [c for c in wanted_cols if c in top_slice.columns]
        top_areas = top_slice[avail_cols].to_dict(orient="records")
        max_area = float(top_slice.iloc[0]["area_m2"])
        pc = top_slice.iloc[0].get("pixel_count") if "pixel_count" in top_slice.columns else None
        max_pixels = int(pc) if pc is not None and pc == pc else None  # pc==pc filters NaN

    result = {
        "tool": "vec.max_polygon",
        "max_area_m2": float(max_area),
        "max_pixel_count": max_pixels,
        "topk_polygons": top_areas,
        "total_polygons": int(len(gdf)),
        "vector_path": vector_path
    }
    return result


# Source: dora/tools/analysis.py L1146–L1171; Apache-2.0.
def ras_sample_point(image_path: str, row: int, col: int) -> str:
    """
    Sample pixel value at a specific location.
    """
    _require_geo_deps("ras.sample_point")
    import rasterio

    with rasterio.open(image_path) as src:
        if row < 0 or row >= src.height or col < 0 or col >= src.width:
            return _stub_result("ras.sample_point",
                                note="Coordinates out of bounds",
                                row=row, col=col,
                                image_bounds=f"0-{src.height}, 0-{src.width}")

        values = src.read()
        pixel_values = {}
        for band_idx in range(src.count):
            pixel_values[band_idx + 1] = int(values[band_idx, row, col])

    return {
        "tool": "ras.sample_point",
        "row": row,
        "col": col,
        "pixel_values": pixel_values,
        "is_inside": True
    }


# Source: dora/tools/analysis.py L1238–L1242; Apache-2.0.
@_tool_guard("ras.sample_point")
def ras_sample_point_tool(image_path: str, row: int, col: int) -> str:
    result = ras_sample_point(image_path, row, col)
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False)


# Source: dora/tools/analysis.py L2326–L2359; Apache-2.0.
@_tool_guard("vec.pixel_to_world")
def vec_pixel_to_world(raster_path: str, pixel_row: int, pixel_col: int) -> str:
    _require_geo_deps("vec.pixel_to_world")
    import rasterio
    if not RASTERIO_OK:
        return _stub_result("vec.pixel_to_world", note="rasterio not available")

    try:
        with rasterio.open(raster_path) as src:
            # Get the affine transform
            transform = src.transform

            # Convert pixel to world coordinates
            # rasterio uses (col, row) order for pixel_inverse
            world_x = transform[2] + transform[0] * pixel_col + transform[1] * pixel_row
            world_y = transform[5] + transform[3] * pixel_col + transform[4] * pixel_row

            # If CRS is not WGS84, convert
            if src.crs is not None and src.crs.to_epsg() != 4326:
                from pyproj import Transformer
                transformer = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
                lon, lat = transformer.transform(world_x, world_y)
            else:
                lon, lat = world_x, world_y

            return {
                "tool": "vec.pixel_to_world",
                "pixel_row": pixel_row,
                "pixel_col": pixel_col,
                "latitude": float(lat),
                "longitude": float(lon),
                "crs": str(src.crs) if src.crs else "unknown"
            }
    except Exception as e:
        return _stub_result("vec.pixel_to_world", error=str(e))


# Source: dora/tools/analysis.py L2219–L2279; Apache-2.0.
def vec_centroid(vector_path: str, feature_idx: int = 0, raster_path: str = None) -> str:
    """
    Calculate the centroid of a polygon/point feature.

    Parameters:
    - vector_path: Path to vector GeoJSON
    - feature_idx: Index of feature to get centroid for (default: 0, the first; -1: the largest)

    Returns:
    - centroid: {lat, lon} or {pixel_row, pixel_col} depending on whether the vector has CRS
    """
    _require_geo_deps("vec.centroid")
    gdf = _read_vector_no_default_crs(vector_path)

    if gdf.empty:
        return {"tool": "vec.centroid", "centroid_x": None, "centroid_y": None,
                "vector_path": vector_path, "note": "Empty input; no features to compute centroid."}

    # If feature_idx is -1, find the largest polygon
    if feature_idx == -1:
        if "area_m2" in gdf.columns and gdf["area_m2"].notna().any():
            feature_idx = gdf["area_m2"].idxmax()
        else:
            # Calculate areas based on geometry
            gdf["temp_area"] = gdf.geometry.area
            feature_idx = gdf["temp_area"].idxmax()

    geom = gdf.loc[feature_idx].geometry
    if geom is None or geom.is_empty:
        return _stub_result("vec.centroid", note="Empty geometry", feature_idx=feature_idx)

    centroid = geom.centroid

    # Check if the vector has a CRS (geographic/projected coordinate system)
    has_crs = gdf.crs is not None

    result = {
        "tool": "vec.centroid",
        "feature_idx": int(feature_idx),
        "geometry_type": geom.geom_type
    }

    if has_crs:
        # Return latitude/longitude (WGS84) for georeferenced vectors
        ll = gpd.GeoSeries([centroid], crs=gdf.crs).to_crs("EPSG:4326").iloc[0]
        result["latitude"] = float(ll.y)
        result["longitude"] = float(ll.x)
        if raster_path:  # pixel position in the grid of a reference raster
            import rasterio
            with rasterio.open(raster_path) as src:
                if src.crs is not None:
                    xy = gpd.GeoSeries([centroid], crs=gdf.crs).to_crs(src.crs).iloc[0]
                    col, row = ~src.transform * (xy.x, xy.y)
                    result["pixel_row"] = float(row)
                    result["pixel_col"] = float(col)
    else:
        # Return pixel_row/pixel_col for pixel coordinates (no CRS)
        result["pixel_row"] = float(centroid.y)
        result["pixel_col"] = float(centroid.x)

    return result


# Source: dora/tools/analysis.py L2303–L2307; Apache-2.0.
@_tool_guard('vec.centroid')
def vec_centroid_tool(vector_path: str, feature_idx: int = 0, raster_path: str = None) -> str:
    result = vec_centroid(vector_path, feature_idx, raster_path)
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False)


# Source: dora/tools/analysis.py L3113–L3140; Apache-2.0.
@_tool_guard('vec.filter_by_area')
def vec_filter_by_area(vector_path: str, min_area_m2: float, pixel_size_m: float) -> str:
    _require_geo_deps("vec.filter_by_area")
    gdf = _read_vector_no_default_crs(vector_path)
    if gdf.empty:
        return {"tool": "vec.filter_by_area", "vector_path": vector_path,
                "original_count": 0, "filtered_count": 0, "removed_count": 0,
                "min_area_m2": float(min_area_m2)}

    if pixel_size_m is None:
        raise ValueError("vec.filter_by_area: pixel_size_m is required for pixel-space vectors.")

    if "pixel_size_m" in gdf.columns:
        px = gdf["pixel_size_m"].fillna(pixel_size_m).astype(float)
    else:
        px = float(pixel_size_m)

    if gdf.crs is None:
        area_m2 = gdf.geometry.area * (px ** 2)
    else:  # georeferenced: measured in metres
        metric, scale = _metric_frame(gdf)
        area_m2 = gpd.GeoSeries(metric.geometry.values, index=gdf.index).area * scale ** 2
    out = gdf[area_m2 >= float(min_area_m2)].copy()

    out["area_m2"] = area_m2.loc[out.index].astype(float)
    out["pixel_size_m"] = px if "pixel_size_m" in out.columns else float(pixel_size_m)

    out_path = _save_gdf(out, "filtered_by_area.geojson")
    return {"tool": "vec.filter_by_area", "vector_path": out_path, "min_area_m2": float(min_area_m2)}


# Source: dora/tools/analysis.py L3458–L3505; Apache-2.0.
@_tool_guard('vec.clip')
def vec_clip(vector_path: str, roi_vector_path: str) -> str:
    _require_geo_deps("vec.clip")
    gdf = _read_vector_no_default_crs(vector_path)
    roi = _read_vector_no_default_crs(roi_vector_path)

    if gdf.empty:
        return {"tool": "vec.clip", "clip_path": None, "input_count": 0,
                "output_count": 0, "input_vector": vector_path,
                "roi_vector": roi_vector_path, "note": "Empty input; 0 features to clip."}
    if roi.empty:
        return {"tool": "vec.clip", "clip_path": None, "input_count": int(len(gdf)),
                "output_count": 0, "input_vector": vector_path,
                "roi_vector": roi_vector_path, "note": "Empty ROI; no clip region."}

    if (gdf.crs is None) != (roi.crs is None):
        logger.warning(
            "vec.clip: CRS mismatch -- gdf.crs=%s, roi.crs=%s. "
            "Results may be empty due to coordinate space incompatibility.",
            gdf.crs,
            roi.crs,
        )

    if gdf.crs and roi.crs and gdf.crs != roi.crs:
        roi = roi.to_crs(gdf.crs)

    roi_geom = roi.geometry.unary_union
    if roi_geom is None or roi_geom.is_empty:
        return {"tool": "vec.clip", "clip_path": None, "input_count": int(len(gdf)),
                "output_count": 0, "input_vector": vector_path,
                "roi_vector": roi_vector_path, "note": "ROI geometry empty after union."}

    clipped = gpd.clip(gdf, roi_geom)
    clipped = clipped[~clipped.geometry.is_empty].copy()

    if "pixel_size_m" in gdf.columns and "pixel_size_m" not in clipped.columns:
        clipped["pixel_size_m"] = gdf["pixel_size_m"].iloc[0]

    out_name = _short_name(f"{Path(vector_path).stem}_CLIP_{Path(roi_vector_path).stem}.geojson")
    clip_path = _save_gdf(clipped, out_name)

    return {
        "tool": "vec.clip",
        "clip_path": clip_path,
        "input_count": int(len(gdf)),
        "output_count": int(len(clipped)),
        "input_vector": vector_path,
        "roi_vector": roi_vector_path
    }


# Source: dora/tools/analysis.py L2850–L2877 (0463254, Apache-2.0).
@_tool_guard("vec.length")
def vec_length(vector_path: str, pixel_size_m: float = None) -> str:
    _require_geo_deps("vec.length")
    gdf = _read_vector_no_default_crs(vector_path)
    if gdf.empty:
        return {"tool": "vec.length", "total_length_m": 0.0, "count": 0,
                "vector_path": vector_path, "note": "Empty input; no features to measure."}
    if gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).any():
        raise ValueError("vec.length measures LineString features, but this layer has polygons: use "
                         "vec.perimeter for their outlines, or vec.road_centerline_extraction for road lengths.")
    if "id" not in gdf.columns:
        gdf["id"] = list(range(1, len(gdf) + 1))

    metric, scale = _metric_frame(gdf, pixel_size_m)
    if scale is None:
        raise ValueError("Need pixel_size_m for pixel-space vectors.")
    gdf["length_m"] = (metric.geometry.length * scale).values

    total_len = float(gdf["length_m"].sum())
    _h = hashlib.md5(vector_path.encode("utf-8")).hexdigest()[:6]
    table_path = OUTPUT_DIR.get() / f"vec_length_table_{_h}.csv"
    _safe_output(table_path)
    if not SUPPRESS_OUTPUT.get():
        gdf.drop(columns=["geometry"]).to_csv(table_path, index=False)

    return {
        "tool": "vec.length",
        "total_length_m": total_len,
        "table_path": str(table_path),
        "input_vector": vector_path
    }


# Source: dora/tools/analysis.py L2895–L2919 (0463254, Apache-2.0).
@_tool_guard("vec.perimeter")
def vec_perimeter(vector_path: str, pixel_size_m: float = None) -> str:
    _require_geo_deps("vec.perimeter")
    gdf = _read_vector_no_default_crs(vector_path)
    if gdf.empty:
        return {"tool": "vec.perimeter", "total_perimeter_m": 0.0, "count": 0,
                "vector_path": vector_path, "note": "Empty input; no features to measure."}
    if "id" not in gdf.columns:
        gdf["id"] = list(range(1, len(gdf) + 1))

    metric, scale = _metric_frame(gdf, pixel_size_m)
    if scale is None:
        raise ValueError("vec.perimeter: pixel-space vectors require pixel_size_m.")
    gdf["perimeter_m"] = (metric.geometry.length * scale).values

    total_p = float(gdf["perimeter_m"].sum())
    _h = hashlib.md5(vector_path.encode("utf-8")).hexdigest()[:6]
    table_path = OUTPUT_DIR.get() / f"vec_perimeter_table_{_h}.csv"
    _safe_output(table_path)
    if not SUPPRESS_OUTPUT.get():
        gdf.drop(columns=["geometry"]).to_csv(table_path, index=False)

    return {
        "tool": "vec.perimeter",
        "total_perimeter_m": total_p,
        "table_path": str(table_path),
        "input_vector": vector_path
    }
