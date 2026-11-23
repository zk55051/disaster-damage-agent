"""Receipt-bound coordinate checks for the independent coordinate_v2 surface."""

import math

import rasterio
from pyproj import Transformer
from pyproj.exceptions import ProjError

from ddagent.hashing import sha256_file_uncached
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.session import InputRecord


def raster_shape(record: InputRecord | Artifact | None) -> tuple[int, int] | None:
    if isinstance(record, InputRecord):
        shape = (record.file.height, record.file.width)
    elif isinstance(record, Artifact) and record.kind == "raster_mask" and record.shape:
        shape = tuple(record.shape)
    else:
        return None
    return shape if len(shape) == 2 and all(type(n) is int and n > 0 for n in shape) else None


def georeferenced(crs, transform) -> bool:
    return bool(crs and transform and len(transform) >= 6
                and all(type(n) in (int, float) and math.isfinite(n) for n in transform[:6])
                and transform[0] * transform[4] - transform[1] * transform[3] != 0)


def validate_coordinate_result(mode: str, raw: dict, args: dict, registry) -> None:
    """Independently inspect the actual file; field names are never provenance."""
    sample = mode == "sample_point"
    path_arg, row_arg, col_arg = ("image_path", "row", "col") if sample else ("raster_path", "pixel_row", "pixel_col")
    record = registry.get(args[path_arg])
    path = record.abs_path if isinstance(record, InputRecord) else record.path
    if sha256_file_uncached(path) != record.sha256:
        raise ValueError("coordinate source no longer matches its receipt")
    if raw.get("tool") != ("ras.sample_point" if sample else "vec.pixel_to_world"):
        raise ValueError("coordinate result names another tool")
    row, col = args[row_arg], args[col_arg]
    if (type(row) is not int or type(col) is not int or type(raw[row_arg]) is not int
            or type(raw[col_arg]) is not int or raw[row_arg] != row or raw[col_arg] != col):
        raise ValueError("invalid pixel coordinate echo")
    with rasterio.open(path) as src:
        if not 0 <= row < src.height or not 0 <= col < src.width or raster_shape(record) != (src.height, src.width):
            raise ValueError("coordinate outside the receipt grid")
        if sample:
            values = src.read(window=((row, row + 1), (col, col + 1)))[:, 0, 0]
            try:
                expected = {str(i): int(value) for i, value in enumerate(values, 1)}
            except (ValueError, OverflowError) as exc:
                raise ValueError("invalid sampled value") from exc
            actual = raw["pixel_values"]
            if (raw["is_inside"] is not True or not isinstance(actual, dict) or actual != expected
                    or any(type(v) is not int for v in actual.values())):
                raise ValueError("sample values contradict the raster")
            return
        if not georeferenced(src.crs, tuple(src.transform)[:6]) or raw["crs"] != str(src.crs):
            raise ValueError("world coordinates lack verified CRS")
        x, y = src.transform * (col, row)  # Fixed DORA uses the pixel corner, not its center.
        if src.crs.to_epsg() != 4326:
            try:
                x, y = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True).transform(x, y, errcheck=True)
            except ProjError as exc:
                raise ValueError("world transformation failed") from exc
        lon, lat = raw["longitude"], raw["latitude"]
        if (any(type(v) not in (int, float) or not math.isfinite(v) for v in (lon, lat, x, y))
                or not -180 <= lon <= 180 or not -90 <= lat <= 90
                or not math.isclose(lon, x, rel_tol=0, abs_tol=1e-9)
                or not math.isclose(lat, y, rel_tol=0, abs_tol=1e-9)):
            raise ValueError("world coordinates contradict the raster")
