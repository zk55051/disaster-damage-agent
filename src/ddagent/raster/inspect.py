"""Closed-file raster/vector headers using the existing T01 FileInfo."""

import warnings
from pathlib import Path

import numpy as np
import pyogrio
import rasterio
from PIL import Image, ImageMode

from ddagent.schemas.session import FileInfo


def inspect_raster(path: str | Path) -> FileInfo:
    """Read a header, never pixel values. Close GDAL handles before returning."""
    path = Path(path)
    if path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
        with Image.open(path) as image:
            return FileInfo(format=image.format, width=image.width, height=image.height,
                            bands=len(image.getbands()), dtype=np.dtype(ImageMode.getmode(image.mode).typestr).name,
                            crs=None, transform=None, is_projected=None, linear_unit=None, feature_count=None)
    # Missing CRS is expected for valid PNG inputs; expose null header fields.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(Path(path)) as dataset:
            return _header(dataset)


def _header(dataset) -> FileInfo:
    crs = dataset.crs
    return FileInfo(format=dataset.driver, width=dataset.width, height=dataset.height,
                    bands=dataset.count, dtype=dataset.dtypes[0], crs=str(crs) if crs else None,
                    transform=list(dataset.transform)[:6] if crs else None,
                    is_projected=crs.is_projected if crs else None,
                    linear_unit=crs.linear_units if crs and crs.is_projected else None,
                    feature_count=None)


def inspect_vector(path: str | Path) -> FileInfo:
    path = Path(path)
    try:
        info = pyogrio.read_info(path)
    except pyogrio.errors.DataSourceError as exc:
        raise ValueError("unreadable vector input") from exc
    crs = info["crs"]
    if crs is None and path.suffix.lower() in {".geojson", ".json"}:
        crs = rasterio.crs.CRS.from_epsg(4326)
    crs = rasterio.crs.CRS.from_user_input(crs) if crs else None
    return FileInfo(format=info["driver"], width=None, height=None, bands=None, dtype=None,
                    crs=str(crs) if crs else None, transform=None,
                    is_projected=crs.is_projected if crs else None,
                    linear_unit=crs.linear_units if crs and crs.is_projected else None,
                    feature_count=info["features"])
