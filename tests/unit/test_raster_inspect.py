"""Headers use the existing T01 FileInfo, with nullable spatial fields."""

import json
from pathlib import Path

import pytest
from PIL import Image

from ddagent.raster.inspect import inspect_raster, inspect_vector
from ddagent.schemas.session import FileInfo

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_projected_geotiff_header_and_closed_handle(tmp_path):
    import shutil

    path = tmp_path / "pre.tif"
    shutil.copyfile(FIXTURES / "rasters/pre_opt.tif", path)
    info = inspect_raster(path)
    assert isinstance(info, FileInfo)
    assert (info.format, info.width, info.height, info.bands, info.dtype) == ("GTiff", 64, 64, 3, "uint8")
    assert info.crs == "EPSG:32628" and info.is_projected and info.linear_unit == "metre"
    assert info.transform == [0.3, 0, 500000, 0, -0.3, 3100000]
    assert info.feature_count is None
    path.rename(tmp_path / "closed.tif")


@pytest.mark.parametrize("format_", ["PNG", "JPEG"])
def test_plain_images_have_no_spatial_fields(tmp_path, format_):
    path = tmp_path / ("image.png" if format_ == "PNG" else "image.jpg")
    Image.new("RGB", (37, 19)).save(path)
    info = inspect_raster(path)
    assert (info.format, info.width, info.height, info.bands, info.dtype) == (format_, 37, 19, 3, "uint8")
    assert (info.crs, info.transform, info.is_projected, info.linear_unit, info.feature_count) == (None,) * 5


def test_geographic_raster_and_geojson_default_crs(tmp_path):
    import rasterio
    from rasterio.transform import from_origin

    path = tmp_path / "geographic.tif"
    with rasterio.open(path, "w", driver="GTiff", width=2, height=3, count=1, dtype="uint16",
                       crs="EPSG:4326", transform=from_origin(-15, 28, 0.01, 0.01)):
        pass
    info = inspect_raster(path)
    assert info.crs == "EPSG:4326" and info.is_projected is False and info.linear_unit is None
    assert info.dtype == "uint16"
    data = json.loads((FIXTURES / "osm_hospitals.geojson").read_text(encoding="utf-8"))
    data.pop("crs")
    vector = tmp_path / "no_crs.geojson"
    vector.write_text(json.dumps(data), encoding="utf-8")
    for input_ in (vector, FIXTURES / "osm_hospitals.geojson"):
        info = inspect_vector(input_)
        assert isinstance(info, FileInfo) and info.format == "GeoJSON"
        assert info.crs == "EPSG:4326" and info.feature_count == 3 and info.is_projected is False
        assert (info.width, info.height, info.bands, info.dtype, info.transform, info.linear_unit) == (None,) * 6


def test_invalid_and_non_raster_inputs_fail(tmp_path):
    path = tmp_path / "bad.tif"
    path.write_bytes(b"not an image")
    for input_ in (path, tmp_path / "missing.tif", FIXTURES / "osm_hospitals.geojson"):
        with pytest.raises((OSError, ValueError)):
            inspect_raster(input_)
    with pytest.raises((OSError, ValueError)):
        inspect_vector(path)
