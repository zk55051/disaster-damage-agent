"""Q1–Q4 authenticate result semantics before the Q5 publication boundary."""

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import rasterio

from ddagent.contracts.loader import Contracts
from ddagent.data.io import read_json
from ddagent.guards.coordinates import validate_coordinate_result
from ddagent.guards.frames import bound_gsd, mask_frame, source_image
from ddagent.guards.measurement import expected_measurements, validate_measurement_file
from ddagent.guards.vectors import expected_vector, validate_centroid, validate_vector_file
from ddagent.hashing import sha256_file, sha256_file_uncached
from ddagent.ids import call_id, format_output_handle
from ddagent.ledger import store as disk
from ddagent.ledger.handles import HandleRegistry
from ddagent.ledger.ledger import Ledger
from ddagent.raster.inspect import inspect_raster, inspect_vector
from ddagent.schemas.errors import ErrorObject, GuardEvent, make_error
from ddagent.schemas.ledger import Artifact, ArtifactCache, ArtifactInput, Producer
from ddagent.schemas.session import InputRecord
from ddagent.timeutil import utc_now_iso

BUILDING_CLASSES = {"1": "intact", "2": "partially damaged", "3": "totally destroyed"}


@dataclass
class PostResult:
    status: str
    events: list[GuardEvent] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    error: ErrorObject | None = None


def event(check: str, code: str, action: str, message: str, **detail) -> GuardEvent:
    return GuardEvent(guard="post", check=check, code=code, action=action, enforced=True,
                      source="tool" if code != "E-14" else "data", message=message, detail=detail)


def _pixels(path: str | Path) -> np.ndarray:
    with rasterio.open(path) as src:
        return src.read(1)


def _features(path: str | Path) -> list[dict]:
    data = read_json(Path(path))
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        raise ValueError("vector output must be a FeatureCollection")
    features = data["features"]
    if any(not isinstance(f, dict) or f.get("type") != "Feature" or "geometry" not in f for f in features):
        raise ValueError("invalid vector features")
    return features


def _empty(record, registry: HandleRegistry) -> bool:
    Ledger(registry).upstream(record.handle)  # Reject cycles/unknown provenance.
    if isinstance(record, Artifact):
        if not (record.valid_empty or record.feature_count == 0):
            return False
        return (not np.any(_pixels(record.path)) if record.kind == "raster_mask" else
                len(_features(record.path)) == 0 if record.kind == "vector" else False)
    return record.file.feature_count == 0 and len(_features(record.abs_path)) == 0


def _null_area_allowed(name: str, raw: dict, args: dict, registry: HandleRegistry,
                       artifacts: list[Artifact]) -> bool:
    """Q-005: independently verify the exact fixed-source nullable branches.

    DORA analysis.py 0463254 L220–266 writes 0 for nonempty vectorize
    features without GSD, so that branch does NOT authorize a null total.
    Intersect L2069–2154 is checked against the actual CPU overlay inputs.
    """
    output = artifacts[0] if len(artifacts) == 1 else None
    if output is None:
        return False
    if name == "ras.vectorize":
        source = registry.get(args["mask_path"])
        path = source.path if isinstance(source, Artifact) else source.abs_path
        return (output.feature_count == 0 and raw.get("count") == 0 and raw.get("total_pixels") == 0
                and not np.isin(_pixels(path), args["classes"]).any())
    if name != "vec.intersect" or args.get("pixel_size_m") is not None:
        return False
    # These are already source-attributed Apache-2.0 CPU compatibility helpers.
    import geopandas as gpd

    from ddagent.dora_bridge.dora_compat import (
        _merge_overlapping,
        _read_vector_no_default_crs,
        normalize_intersection_geometry,
    )

    records = [registry.get(args[p]) for p in ("vector_a_path", "vector_b_path")]
    a, b = [_read_vector_no_default_crs(r.path if isinstance(r, Artifact) else r.abs_path) for r in records]
    a, b = normalize_intersection_geometry(a), normalize_intersection_geometry(b)
    if a.empty or b.empty:
        return output.feature_count == 0 and all(raw.get(k) == 0 for k in
            ("intersection_count", "intersecting_a_count", "intersecting_b_count"))
    if a.crs and b.crs and a.crs != b.crs:
        b = b.to_crs(a.crs)
    inter = gpd.overlay(_merge_overlapping(a), _merge_overlapping(b), how="intersection", keep_geom_type=True)
    inter = inter[~inter.geometry.is_empty]
    if inter.empty:
        return output.feature_count == 0 and all(raw.get(k) == 0 for k in
            ("intersection_count", "intersecting_a_count", "intersecting_b_count"))
    if inter.crs is not None or len(inter) != output.feature_count:
        return False
    for col in inter.columns:
        if col.startswith("pixel_size_m"):
            values = inter[col].dropna()
            if len(values):
                try:
                    float(values.iloc[0])
                    return False  # DORA can infer area from this property.
                except (TypeError, ValueError):
                    pass
    return all((f.get("properties") or {}).get("area_m2") is None for f in _features(output.path))


def check_outputs(contracts: Contracts, name: str, raw: dict, *, session, step: int,
                  args: dict, registry: HandleRegistry, source_root: Path,
                  started_at: float, mtime_tolerance_s: float,
                  cache_hashes: dict[str, str] | None = None, cache_key: str | None = None) -> PostResult:
    """Same checks for every profile; cache hashes are internal validated receipts."""
    tool = contracts.tools[name]
    events, artifacts = [], []
    check = "Q1"
    try:
        if not isinstance(raw, dict):
            raise ValueError("tool returned no JSON object")
        if raw.get("status") == "stub" or "error" in raw:
            error = make_error("E-06", "tool returned stub or error",
                               subcode="oom" if "out of memory" in str(raw.get("error", "")).lower() else None)
            return PostResult("failed", [event("Q1", "E-06", "reject", error.message)], error=error)
        matched = next((rule for rule in contracts.empty_notes(name)
                        if rule.pattern in str(raw.get("note", ""))), None)
        empty_note = matched is not None and matched.semantics == "empty_input"
        vector_expected, vector_branch = None, None
        measurements = None
        if tool.measurement:
            measurements = expected_measurements(tool.measurement, raw, args, registry)
            empty_note = measurements.empty
            matched = None
        if tool.vector_result == "centroid":
            empty_note = validate_centroid(raw, args, registry)
            matched = None
        elif tool.vector_result:
            vector_expected, vector_branch = expected_vector(tool.vector_result, raw, args, registry)
            empty_note = vector_branch in {"empty", "echo"}
            matched = None
        relevant = [registry.get(args[p]) for p, spec in tool.params.items()
                    if spec.kind in {"raster_in", "vector_in"} and p in args]
        if matched and (matched.semantics == "missing_input" or not relevant or
                        not all(_empty(r, registry) for r in relevant)):
            error = make_error("E-14", "empty result is not supported by all input receipts")
            return PostResult("failed", [event("Q1", "E-14", "reject", error.message)], error=error)
        for key in tool.outputs:
            if measurements is not None and empty_note and key == "table_path":
                continue
            if key not in raw or (raw[key] is None and not empty_note):
                raise ValueError("missing or null output path")
        nullable = next((key for key, rule in tool.output_exceptions.items()
                         if rule in {"vectorize_empty_area", "intersect_uncomputable_area"}), None)
        for key in tool.value_outputs:
            if key not in raw:
                if (tool.output_exceptions.get(key) == "buffer_empty_distance"
                        and empty_note and raw.get("buffer_path") is None):
                    continue
                raise ValueError("missing value output")
            if raw[key] is None and key != nullable:
                raise ValueError("null value output")
        if tool.coordinate_result:
            validate_coordinate_result(tool.coordinate_result, raw, args, registry)
        warnings = [key for key in tool.warn_keys if key in raw]
        used = [ArtifactInput(param=p, handle=args[p], sha256=registry.get(args[p]).sha256)
                for p in contracts.path_params(name) if args.get(p) is not None]
        check = "Q2"
        for key, spec in tool.outputs.items():
            derived = raw.get(key) is None or vector_branch == "echo"
            if derived and measurements is not None:
                source_root.mkdir(parents=True, exist_ok=True)
                path = disk.child(source_root, f"empty_{call_id(step)}_{key}.csv")
                with path.open("x", encoding="utf-8", newline="") as stream:
                    measurements.to_csv(stream, index=False)
            elif derived:
                # Artifact.path is a required string in T01: retain raw null,
                # materialize an explicitly derived empty FC for lineage only.
                source_root.mkdir(parents=True, exist_ok=True)
                path = disk.child(source_root, f"empty_{call_id(step)}_{key}.geojson")
                if path.exists():
                    raise ValueError("derived empty output already exists")
                empty_data = {"type": "FeatureCollection", "features": []}
                if vector_expected is not None and vector_expected.crs is not None:
                    empty_data["crs"] = {"type": "name", "properties": {"name": str(vector_expected.crs)}}
                disk.write_json(path, empty_data)
            else:
                if not isinstance(raw[key], str) or not Path(raw[key]).is_absolute():
                    raise ValueError("invalid output path")
                relative = Path(raw[key]).relative_to(source_root)
                path = disk.child(source_root, *relative.parts)
            if not path.is_file() or path.stat().st_size <= 0:
                raise ValueError("missing or empty output file")
            digest = sha256_file_uncached(path) if cache_hashes is not None else sha256_file(path)
            if cache_hashes is not None:
                if cache_hashes.get(key) != digest:
                    raise ValueError("cached output SHA mismatch")
            elif path.stat().st_mtime < started_at - mtime_tolerance_s:
                raise ValueError("stale output file")
            source = registry.get(args[spec.frame_from or spec.grid_from]) if spec.frame_from or spec.grid_from else None
            grid = (source.grid_source if isinstance(source, Artifact) else
                    source.handle if source and source.file.width is not None else None)
            gsd, gsd_source = bound_gsd(source_image(source, registry, contracts))
            values, schema = None, None
            header = None
            file_georeferenced = False
            if spec.kind == "raster_mask":
                header = inspect_raster(path)
                file_georeferenced = bool(header.crs)
                schema = raw.get(spec.class_schema_key)
                if schema != BUILDING_CLASSES:
                    raise ValueError("invalid building class schema")
                grid_record = registry.get(grid)
                shape = ([grid_record.file.height, grid_record.file.width] if isinstance(grid_record, InputRecord)
                         else grid_record.shape)
                if [header.height, header.width] != shape or header.dtype != "uint8" or header.bands != 1:
                    raise ValueError("mask shape or dtype mismatch")
                values = [int(v) for v in np.unique(_pixels(path))]
                if not set(values) <= {0, *map(int, schema)}:
                    raise ValueError("mask class value out of range")
                valid_empty = values == [0]
                frame = mask_frame(header, grid)
            elif spec.kind == "vector":
                features = _features(path)
                if vector_expected is not None:
                    validate_vector_file(path, vector_expected)
                header = inspect_vector(path)
                file_georeferenced = bool(read_json(path).get("crs"))
                if header.feature_count != len(features):
                    raise ValueError("vector feature count mismatch")
                count_key = {"ras.vectorize": "count", "vec.intersect": "intersection_count"}.get(name)
                if count_key and (type(raw[count_key]) is not int or raw[count_key] != len(features)):
                    raise ValueError("reported vector count contradicts file")
                valid_empty, frame = not features, source.frame if source else "unknown"
                if empty_note and not valid_empty:
                    raise ValueError("empty input note contradicts output file")
                schema = source.class_schema if isinstance(source, Artifact) else None
            elif spec.kind == "table" and measurements is not None:
                validate_measurement_file(path, measurements, f"{tool.measurement}_m")
                valid_empty, frame = measurements.empty, "unknown"
            else:
                raise ValueError("unsupported output kind")
            extra = (["gateway materialized empty FeatureCollection from verified DORA "
                      + ("input echo" if vector_branch == "echo" else "null output")] if derived else [])
            if derived and measurements is not None:
                extra = ["gateway materialized header-only CSV from verified empty input and omitted DORA table"]
            handle = format_output_handle(step, key)
            artifacts.append(Artifact(handle=handle, key=f"{session.run_id}/{session.task_id}/{session.attempt_id}/{handle}",
                call_id=call_id(step), output_key=key, kind=spec.kind,
                producer=Producer(tool=name, step_idx=step, category=tool.category), inputs=used,
                path=str(path), sha256=digest, format=header.format if header else "CSV", size_bytes=path.stat().st_size,
                shape=[header.height, header.width] if spec.kind == "raster_mask" else None,
                dtype=header.dtype if header else None, value_set=values, class_schema=schema, grid_source=grid,
                file_georeferenced=file_georeferenced,
                frame=frame, gsd_m=gsd, gsd_source=gsd_source,
                feature_count=header.feature_count if header else None, valid_empty=valid_empty, warnings=warnings + extra,
                cache=ArtifactCache(hit=cache_hashes is not None, cache_key=cache_key), created_at=utc_now_iso()))
        if nullable and raw[nullable] is None and not _null_area_allowed(name, raw, args, registry, artifacts):
            raise ValueError("nullable area branch is not supported by inputs and output")
        for artifact in artifacts:
            if artifact.valid_empty:
                events.append(event("Q3", "E-07", "info", "valid empty result", handle=artifact.handle))
        if tool.vector_result == "centroid" and empty_note:
            events.append(event("Q3", "E-07", "info", "verified empty centroid input"))
        for key in warnings:
            events.append(event("Q4", "E-08", "warn", "nonfatal tool warning", key=key))
        return PostResult("ok", events, artifacts)
    except (OSError, ValueError, TypeError, KeyError, rasterio.errors.RasterioError):
        # Keep paths and dependency diagnostics internal; the public error is fixed.
        error = make_error("E-16", "tool output failed validation")
        return PostResult("failed", events + [event(check, "E-16", "reject", error.message)], error=error)
