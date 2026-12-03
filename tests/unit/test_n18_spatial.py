import csv
import io
import json
from types import SimpleNamespace

import numpy as np
import pytest
from rasterio.warp import transform_geom
from shapely.geometry import box, mapping

from ddagent.product import spatial
from ddagent.product.review import Inventory


def feature(x, y):
    outline = transform_geom("EPSG:32628", "EPSG:4326", mapping(box(500000 + x, 3099998 - y,
                                                                  500002 + x, 3100000 - y)))
    return {"type": "Feature", "properties": {"external_note": "unused"}, "geometry": outline}


def collection(*features):
    return io.BytesIO(json.dumps({"type": "FeatureCollection", "features": features}).encode())


def test_field_check_export_and_building_majority(tmp_path, monkeypatch):
    grid = {"width": 8, "height": 6, "affine": [1, 0, 500000, 0, -1, 3100000], "crs": "EPSG:32628",
            "corners_wgs84": []}
    polygons, binding = spatial.prepare_outlines(collection(feature(1, 1), feature(4, 1), feature(10, 10)), grid)
    assert b"external_note" not in polygons
    receipt = {"working_grid": grid, "building_footprints": binding, "valid_footprint": {"mask_sha256": None}}
    monkeypatch.setattr(spatial, "read_preprocess", lambda _: receipt)
    (tmp_path / spatial.OUTLINES).write_bytes(polygons)
    case = SimpleNamespace(public_root=tmp_path / "public")
    indices = np.zeros((6, 8), dtype=np.int32)
    indices[1:3, 1:3] = 1
    inventory = Inventory({}, 1., {"2-0": {"serial": 1, "level": 2}}, indices)
    view = spatial.spatial_view(case, inventory, [{"key": "2-0", "centroid_px": [1.5, 1.5]}],
                                [{"key": "missed-1", "centroid_px": [4., 2.]}])
    assert view["buildings"]["total"] == 3 and view["buildings"]["level_2"] == 1
    assert view["buildings"]["unresolved"] == 2
    points = json.loads(spatial.coordinate_export(view, "priority.geojson"))["features"]
    assert points[0]["geometry"]["coordinates"] == pytest.approx(view["points"]["2-0"]["wgs84"])
    assert points[1]["properties"]["queue"] == "疑似漏检待核查"
    rows = list(csv.DictReader(io.StringIO(spatial.coordinate_export(view, "priority.csv").decode("utf-8-sig"))))
    assert float(rows[0]["pixel_col"]) == 1.5 and float(rows[0]["longitude"]) == points[0]["geometry"]["coordinates"][0]
    (tmp_path / spatial.OUTLINES).write_bytes(b"[]")
    with pytest.raises(ValueError, match="回执"):
        spatial.spatial_view(case, inventory, [], [])


def test_uncalibrated_png_has_no_geographic_geometry():
    view = spatial.spatial_view(None, None, [{"key": "3-0", "centroid_px": [5, 9]}], [])
    feat, = json.loads(spatial.coordinate_export(view, "priority.geojson"))["features"]
    assert feat["geometry"] is None and feat["properties"]["pixel_row"] == 9
    assert view["buildings"] is None and not view["georeferenced"]


def test_reject_ambiguous_footprints_and_missing_reference():
    polygon = feature(1, 1)
    with pytest.raises(ValueError, match="重叠"):
        spatial.prepare_outlines(collection(polygon, polygon), {"crs": "EPSG:32628"})
    with pytest.raises(ValueError, match="地理参考"):
        spatial.prepare_outlines(collection(polygon), {"crs": None})
