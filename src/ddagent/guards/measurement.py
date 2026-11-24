"""Authenticate pinned DORA line/polygon measurements against their input receipt."""

import csv
import io
import math
from pathlib import Path

import pandas as pd

from ddagent.dora_bridge.dora_compat import _metric_frame
from ddagent.guards.vectors import checked_vector
from ddagent.ledger.handles import HandleRegistry


def expected_measurements(mode: str, raw: dict, args: dict, registry: HandleRegistry) -> pd.DataFrame:
    record = registry.get(args["vector_path"])
    layer = checked_vector(record)
    metric_column = f"{mode}_m"
    total_key = f"total_{metric_column}"
    total = raw.get(total_key)
    if raw.get("tool") != f"vec.{mode}" or type(total) not in (int, float) or not math.isfinite(total):
        raise ValueError("invalid measurement envelope")
    if layer.empty:
        if (set(raw) != {"vector_path", "count", "note", "tool", total_key}
                or raw["vector_path"] != record.path or total != 0
                or type(raw["count"]) is not int or raw["count"] != 0
                or raw["note"] != "Empty input; no features to measure."):
            raise ValueError("invalid empty measurement")
    elif (set(raw) != {"tool", total_key, "input_vector", "table_path"}
          or raw["input_vector"] != record.path or not isinstance(raw["table_path"], str)):
        raise ValueError("invalid nonempty measurement")
    fields = layer.drop(columns=layer.geometry.name).copy()
    if "id" not in fields:
        fields["id"] = range(1, len(layer) + 1)
    values = []
    if not layer.empty:
        allowed = ("LineString", "MultiLineString") if mode == "length" else ("Polygon", "MultiPolygon")
        if (not layer.geometry.geom_type.isin(allowed).all() or layer.geometry.is_empty.any()
                or not layer.geometry.is_valid.all()):
            raise ValueError("geometry does not support this measurement")
        if layer.crs is None and not record.frame.startswith("pixel:"):
            raise ValueError("missing pixel frame")
        metric, scale = _metric_frame(layer, args.get("pixel_size_m"))
        if scale is None or not math.isfinite(scale) or scale <= 0:
            raise ValueError("invalid measurement scale")
        values = [float(value) * scale for value in metric.geometry.length]
        if any(not math.isfinite(value) or value < 0 for value in values):
            raise ValueError("nonfinite measurement")
    if not math.isclose(total, math.fsum(values), rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("total contradicts source geometry")
    fields[metric_column] = values
    return fields


def validate_measurement_file(path: Path, fields: pd.DataFrame, metric_column: str) -> None:
    """Compare preserved attributes/IDs in order and independently calculated values."""
    if path.suffix.lower() != ".csv":
        raise ValueError("measurement output must be CSV")
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = csv.reader(stream, strict=True)
            header = next(rows, None)
            if header != list(fields.columns) or len(set(header)) != len(header):
                raise ValueError("measurement columns differ from source")
            index = header.index(metric_column)
            expected = csv.reader(io.StringIO(fields.to_csv(index=False), newline=""), strict=True)
            next(expected)
            for row, reference in zip(rows, expected, strict=True):
                if len(row) != len(header):
                    raise ValueError("invalid measurement table width")
                value = float(row.pop(index))
                target = float(reference.pop(index))
                if row != reference or not math.isfinite(value) or not math.isclose(
                    value, target, rel_tol=1e-9, abs_tol=1e-9
                ):
                    raise ValueError("measurement row differs from source")
    except csv.Error as exc:
        raise ValueError("invalid measurement CSV") from exc
