"""T03 minimal header inspection only; mask/grid/overlay validation belongs to T05."""

import warnings
from pathlib import Path

import rasterio


def inspect_raster(path: str | Path) -> dict:
    """Read a header, never pixel values. Close GDAL handles before returning."""
    # Missing CRS is expected for valid PNG inputs; expose null header fields.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(Path(path)) as dataset:
            return _header(dataset)


def _header(dataset) -> dict:
    crs = dataset.crs
    return {"format": dataset.driver, "width": dataset.width, "height": dataset.height,
            "bands": dataset.count, "dtype": dataset.dtypes[0], "crs": str(crs) if crs else None,
            "transform": list(dataset.transform)[:6] if crs else None,
            "is_projected": crs.is_projected if crs else None,
            "linear_unit": crs.linear_units if crs and crs.is_projected else None,
            "feature_count": None}
