"""Pure frame derivation and GSD provenance (03 §5.7–§5.8)."""

import math

from ddagent.contracts.loader import Contracts
from ddagent.ledger.handles import HandleRegistry
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.session import FileInfo, InputRecord


def input_frame(handle: str, header: FileInfo, *, vector: bool = False) -> str:
    if header.crs:
        return f"world:{header.crs}"
    if vector:
        return "world:EPSG:4326" if header.format in {"GeoJSON", "JSON"} else "unknown"
    return f"pixel:{handle}"


def mask_frame(header: FileInfo, grid_source: str | None) -> str:
    return f"world:{header.crs}" if header.crs else f"pixel:{grid_source}" if grid_source else "unknown"


def source_image(record: InputRecord | Artifact | None, registry: HandleRegistry,
                 contracts: Contracts) -> InputRecord | None:
    """Follow only grid_source / the producing output's frame_from edge.

    Never search arbitrary parents or trust another session's cached GSD.
    Unknown references, ambiguous edges and cycles have no binding source.
    """
    seen = set()
    while record is not None:
        if record.handle in seen:
            return None
        seen.add(record.handle)
        if isinstance(record, InputRecord):
            return record if record.file.width is not None else None
        if record.kind == "raster_mask":
            parent = record.grid_source
        elif record.kind == "vector":
            tool = contracts.tools.get(record.producer.tool)
            output = tool.outputs.get(record.output_key) if tool else None
            edges = [edge.handle for edge in record.inputs if output and edge.param == output.frame_from]
            parent = edges[0] if len(edges) == 1 else None
        else:
            return None
        try:
            record = registry.get(parent) if parent else None
        except ValueError:
            return None
    return None


def positive(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def within_one_percent(reference: float, value: float) -> bool:
    difference, limit = abs(reference - value), .01 * reference
    # Inclusive threshold, allowing only binary floating-point roundoff.
    return difference <= limit or math.isclose(difference, limit, rel_tol=1e-12, abs_tol=0.)


def gsd_candidates(record: InputRecord | None) -> tuple[float | None, float | None]:
    if record is None:
        return None, None
    declared = record.declared.pixel_size_m
    declared = declared if positive(declared) else None
    header, measured = record.file, None
    if header.is_projected and header.linear_unit == "metre" and header.transform:
        x, y = abs(header.transform[0]), abs(header.transform[4])
        if positive(x) and positive(y) and within_one_percent(x, y):
            measured = x
    return declared, measured


def bound_gsd(record: InputRecord | None) -> tuple[float | None, str | None]:
    declared, measured = gsd_candidates(record)
    if declared is not None:
        return declared, "input_data." + record.handle[4:].rsplit(".", 1)[0] + ".pixel_size_m"
    if measured is not None:
        return measured, record.handle + ".file.transform"
    return None, None
