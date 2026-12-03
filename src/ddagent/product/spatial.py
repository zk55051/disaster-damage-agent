"""Field-check coordinates and optional operator-supplied, WGS84 building outlines."""

import csv
import io
import json

import numpy as np
from affine import Affine
from rasterio.features import rasterize
from rasterio.warp import transform_geom
from shapely import STRtree
from shapely.affinity import affine_transform
from shapely.errors import ShapelyError
from shapely.geometry import box, shape

from ddagent.data.io import json_bytes
from ddagent.hashing import sha256_bytes
from ddagent.product.health import read_preprocess
from ddagent.product.preprocess import pixel_to_wgs84, read_valid_mask

MAX_OUTLINE_BYTES = 2 * 1024 * 1024
OUTLINES = "building-footprints.json"


def prepare_outlines(stream, grid):
    if not grid["crs"]:
        raise ValueError("建筑轮廓需要带地理参考的双期 GeoTIFF。")
    raw = stream.read(MAX_OUTLINE_BYTES + 1)
    if len(raw) > MAX_OUTLINE_BYTES:
        raise ValueError("建筑轮廓超过 2 MiB。")
    try:
        doc = json.loads(raw)
        if (doc["type"] != "FeatureCollection" or "crs" in doc or not isinstance(doc["features"], list)
                or not 1 <= len(doc["features"]) <= 2000):
            raise ValueError
        outlines, geoms = [], []
        for feature in doc["features"]:
            geometry = feature["geometry"]
            if feature["type"] != "Feature" or geometry["type"] not in {"Polygon", "MultiPolygon"}:
                raise ValueError
            geom = shape(geometry)
            if geom.is_empty or not geom.is_valid or geom.has_z or not np.isfinite(geom.bounds).all():
                raise ValueError
            west, south, east, north = geom.bounds
            if west < -180 or east > 180 or south < -90 or north > 90 or east - west >= 180:
                raise ValueError
            geoms.append(geom)
            # Discard external attributes. One geometry denotes one supplied building.
            outlines.append(geom.__geo_interface__)
        tree = STRtree(geoms)
        for i, geom in enumerate(geoms):
            for j in tree.query(geom, predicate="intersects"):
                if j < i and not geom.touches(geoms[j]):
                    raise ValueError
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, RecursionError, OverflowError, ShapelyError) as exc:
        raise ValueError("建筑轮廓须为 WGS84 GeoJSON，每栋一个互不重叠的有效面，最多 2000 栋。") from exc
    data = json_bytes(outlines)
    return data, {"count": len(outlines), "sha256": sha256_bytes(raw), "geometry_sha256": sha256_bytes(data)}


def _building_counts(case, receipt, inventory):
    from ddagent.product.cases import _local_path

    binding = receipt["building_footprints"]
    data = _local_path(case.public_root.parent / OUTLINES).read_bytes()
    if sha256_bytes(data) != binding["geometry_sha256"]:
        raise ValueError("建筑轮廓与登记回执不一致")
    outlines = json.loads(data)
    grid = receipt["working_grid"]
    if (grid["height"], grid["width"]) != inventory.grid.shape or len(outlines) != binding["count"]:
        raise ValueError("建筑轮廓与工作网格不一致")
    inverse = ~Affine(*grid["affine"])
    affine = (inverse.a, inverse.b, inverse.d, inverse.e, inverse.c, inverse.f)
    bounds = box(0, 0, grid["width"], grid["height"])
    shapes = []
    for index, outline in enumerate(outlines, 1):
        projected = transform_geom("EPSG:4326", grid["crs"], outline)
        poly = affine_transform(shape(projected), affine)
        if bounds.covers(poly):
            shapes.append((poly, index))
    counts = {f"level_{i}": 0 for i in (1, 2, 3)}
    if shapes:
        ids = rasterize(shapes, out_shape=inventory.grid.shape, dtype="int32", transform=Affine.identity())
        valid = read_valid_mask(case, receipt)
        invalid_ids = set(np.unique(ids[~valid])) if valid is not None else set()
        levels = np.zeros(len(inventory.regions) + 1, dtype=np.uint8)
        for r in inventory.regions.values():
            levels[r["serial"]] = r["level"]
        histogram = np.bincount((ids * 4 + levels[inventory.grid]).ravel(),
                                minlength=(len(outlines) + 1) * 4).reshape(-1, 4)
        for index, pixels in enumerate(histogram[1:], 1):
            winner = int(pixels.argmax())
            if index not in invalid_ids and winner and pixels[winner] > pixels.sum() / 2:
                counts[f"level_{winner}"] += 1
    return {"total": len(outlines), **counts, "unresolved": len(outlines) - sum(counts.values()),
            "sha256": binding["sha256"], "method": "按每栋轮廓内像元中心计数；单一建筑类别过半才归级。"
            "超出覆盖范围、含无效像元、背景占优或无多数的轮廓留待核查。"}


def spatial_view(case, inventory, ordered, missed):
    receipt = read_preprocess(case) if case else None
    grid = receipt["working_grid"] if receipt else {}
    points = {}
    for row in [*ordered, *missed]:
        col, line = row["centroid_px"]
        point = pixel_to_wgs84(receipt, col, line) if grid.get("crs") else None
        points[row["key"]] = {"centroid_px": [col, line], "wgs84": list(point) if point else None}
    buildings = _building_counts(case, receipt, inventory) if receipt and receipt.get("building_footprints") else None
    return {"points": points, "corners_wgs84": grid.get("corners_wgs84"), "buildings": buildings,
            "georeferenced": bool(grid.get("crs"))}


def coordinate_export(view, key):
    rows, features = [], []
    for identifier, p in view["points"].items():
        col, line = p["centroid_px"]
        pos = p["wgs84"]
        kind = "疑似漏检待核查" if identifier.startswith("missed-") else "优先复核斑块"
        props = {"region": identifier, "queue": kind, "pixel_col": col, "pixel_row": line}
        features.append({"type": "Feature", "properties": props,
                         "geometry": {"type": "Point", "coordinates": pos} if pos else None})
        rows.append({**props, "longitude": pos[0] if pos else "", "latitude": pos[1] if pos else ""})
    if key == "priority.geojson":
        return json_bytes({"type": "FeatureCollection", "features": features})
    if key != "priority.csv":
        raise ValueError("未知坐标导出格式")
    target = io.StringIO(newline="")
    writer = csv.DictWriter(target, fieldnames=["region", "queue", "pixel_col", "pixel_row", "longitude", "latitude"])
    writer.writeheader()
    writer.writerows(rows)
    return target.getvalue().encode("utf-8-sig")
