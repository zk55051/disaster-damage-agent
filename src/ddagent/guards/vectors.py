"""Independent file and conditional-result checks for vector_analysis_v2."""

import math
from pathlib import Path

import geopandas as gpd
import rasterio

from ddagent.data.io import read_json
from ddagent.dora_bridge.dora_compat import _metric_frame, _read_vector_no_default_crs
from ddagent.guards.coordinates import georeferenced
from ddagent.hashing import sha256_file_uncached
from ddagent.schemas.ledger import Artifact


def checked_vector(record):
    if not isinstance(record, Artifact) or record.kind != "vector":
        raise ValueError("conditional vector result requires a committed vector receipt")
    path = record.path
    if sha256_file_uncached(path) != record.sha256:
        raise ValueError("vector changed after receipt")
    layer = _read_vector_no_default_crs(path)
    if len(layer) != record.feature_count:
        raise ValueError("vector feature count contradicts receipt")
    if (layer.crs is not None) != record.frame.startswith("world:"):
        raise ValueError("vector CRS contradicts receipt frame")
    if layer.crs is not None and record.frame != f"world:{layer.crs}":
        from pyproj import CRS
        if CRS(record.frame.removeprefix("world:")) != layer.crs:
            raise ValueError("vector CRS differs from receipt")
    return layer


def pixel_sizes(path: str) -> list:
    """Executor samples attributes; pure P6 compares them with the bound GSD."""
    return [(feature.get("properties") or {}).get("pixel_size_m")
            for feature in read_json(Path(path))["features"]]


def _number(raw: dict, key: str, expected: float) -> None:
    value = raw.get(key)
    if (type(value) not in (int, float) or not math.isfinite(value)
            or not math.isfinite(expected) or not math.isclose(value, expected, rel_tol=1e-9, abs_tol=1e-9)):
        raise ValueError("vector value contradicts actual geometry")


def _count(raw: dict, key: str, expected: int) -> None:
    if type(raw.get(key)) is not int or raw[key] != expected:
        raise ValueError("vector count contradicts actual file")


def validate_centroid(raw: dict, args: dict, registry) -> bool:
    """Return true only for the fixed-source, independently verified empty branch."""
    record = registry.get(args["vector_path"])
    layer = checked_vector(record)
    if raw.get("tool") != "vec.centroid":
        raise ValueError("wrong centroid tool")
    if layer.empty:
        if (raw.get("centroid_x", 1) is not None or raw.get("centroid_y", 1) is not None
                or raw.get("note") != "Empty input; no features to compute centroid."
                or raw.get("vector_path") != record.path
                or set(raw) != {"tool", "centroid_x", "centroid_y", "vector_path", "note"}):
            raise ValueError("unsupported empty centroid result")
        return True
    index = args.get("feature_idx", 0)
    if index == -1:
        index = (layer["area_m2"].idxmax() if "area_m2" in layer and layer["area_m2"].notna().any()
                 else layer.geometry.area.idxmax())
    if index not in layer.index:
        raise ValueError("centroid feature unavailable")
    geom = layer.loc[index].geometry
    if geom is None or geom.is_empty:
        raise ValueError("empty geometry cannot supply centroid")
    _count(raw, "feature_idx", int(index))
    if raw.get("geometry_type") != geom.geom_type:
        raise ValueError("centroid geometry type differs")
    point = geom.centroid
    fields = {"tool", "feature_idx", "geometry_type"}
    if layer.crs is not None:
        ll = gpd.GeoSeries([point], crs=layer.crs).to_crs("EPSG:4326").iloc[0]
        _number(raw, "longitude", ll.x)
        _number(raw, "latitude", ll.y)
        if not -180 <= ll.x <= 180 or not -90 <= ll.y <= 90:
            raise ValueError("centroid outside WGS84")
        fields |= {"longitude", "latitude"}
    else:
        _number(raw, "pixel_row", point.y)
        _number(raw, "pixel_col", point.x)
        fields |= {"pixel_row", "pixel_col"}
    if args.get("raster_path") is not None:
        raster = registry.get(args["raster_path"])
        path = raster.path if isinstance(raster, Artifact) else raster.abs_path
        if sha256_file_uncached(path) != raster.sha256:
            raise ValueError("centroid raster changed")
        with rasterio.open(path) as src:
            if not georeferenced(src.crs, tuple(src.transform)):
                raise ValueError("centroid raster is not georeferenced")
            if layer.crs is None:
                grid = record.grid_source
                if grid != (raster.grid_source if isinstance(raster, Artifact) else raster.handle):
                    raise ValueError("centroid raster uses another pixel grid")
            else:
                xy = gpd.GeoSeries([point], crs=layer.crs).to_crs(src.crs).iloc[0]
                col, row = ~src.transform * (xy.x, xy.y)
                _number(raw, "pixel_row", row)
                _number(raw, "pixel_col", col)
                fields |= {"pixel_row", "pixel_col"}
    if set(raw) != fields:
        raise ValueError("centroid has missing or unexpected coordinate fields")
    return False


def expected_vector(mode: str, raw: dict, args: dict, registry):
    """Recompute selection/clip from receipt files; never trust nullable paths."""
    record = registry.get(args["vector_path"])
    layer = checked_vector(record)
    if raw.get("tool") != "vec." + mode:
        raise ValueError("wrong vector tool")
    if mode == "filter_by_area":
        _number(raw, "min_area_m2", args["min_area_m2"])
        if layer.empty:
            if raw.get("vector_path") != record.path:
                raise ValueError("empty filter must echo exact input")
            for key in ("original_count", "filtered_count", "removed_count"):
                _count(raw, key, 0)
            return layer, "echo"
        px = (layer["pixel_size_m"].fillna(args["pixel_size_m"]).astype(float)
              if "pixel_size_m" in layer else float(args["pixel_size_m"]))
        if layer.crs is None:
            areas = layer.geometry.area * px ** 2
        else:
            metric, scale = _metric_frame(layer)
            areas = gpd.GeoSeries(metric.geometry.values, index=layer.index).area * scale ** 2
        expected = layer[areas >= float(args["min_area_m2"])].copy()
        expected["area_m2"] = areas.loc[expected.index].astype(float)
        expected["pixel_size_m"] = px if "pixel_size_m" in expected else float(args["pixel_size_m"])
        return expected, "file"
    roi = checked_vector(registry.get(args["roi_vector_path"]))
    note = None
    if layer.empty:
        note = "Empty input; 0 features to clip."
    elif roi.empty:
        note = "Empty ROI; no clip region."
    else:
        if (layer.crs is None) != (roi.crs is None):
            raise ValueError("clip cannot mix pixel/world coordinates")
        if layer.crs and roi.crs and layer.crs != roi.crs:
            roi = roi.to_crs(layer.crs)
        union = roi.geometry.union_all()
        if union is None or union.is_empty:
            note = "ROI geometry empty after union."
    if note is not None:
        if raw.get("note") != note or raw.get("clip_path", 1) is not None:
            raise ValueError("unsupported null clip output")
        expected = layer.iloc[:0].copy()
    else:
        if "note" in raw or raw.get("clip_path") is None:
            raise ValueError("clip result does not match non-null branch")
        expected = gpd.clip(layer, union)
        expected = expected[~expected.geometry.is_empty].copy()
    _count(raw, "input_count", len(layer))
    _count(raw, "output_count", len(expected))
    if raw.get("input_vector") != record.path or raw.get("roi_vector") != registry.get(args["roi_vector_path"]).path:
        raise ValueError("clip echoes wrong inputs")
    return expected, "empty" if note is not None else "file"


def validate_vector_file(path: Path, expected) -> None:
    actual = _read_vector_no_default_crs(str(path))
    if len(actual) != len(expected) or actual.crs != expected.crs:
        raise ValueError("vector output length or CRS differs")
    if any(g is None or g.is_empty for g in actual.geometry) or any(g is None or g.is_empty for g in expected.geometry):
        raise ValueError("null or empty feature geometry is not a valid vector output")
    # Preserve feature/attribute association without depending on driver row order.
    remaining = list(actual.iterrows())
    for _, row in expected.iterrows():
        match = next((i for i, (_, candidate) in enumerate(remaining)
                      if row.geometry.equals(candidate.geometry) and all(
                          column in candidate and (candidate[column] == row[column]
                              or (candidate[column] is None and row[column] is None))
                          for column in expected.columns if column != expected.geometry.name)), None)
        if match is None:
            raise ValueError("vector geometry or properties differ")
        remaining.pop(match)
