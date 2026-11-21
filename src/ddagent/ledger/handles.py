"""Minimal atomic output commit, shared with the future Q5 implementation."""

from pathlib import Path

from ddagent.contracts.loader import ToolContract
from ddagent.dora_bridge.paths import session_directory
from ddagent.hashing import sha256_file
from ddagent.ids import call_id, format_output_handle, session_dir_id
from ddagent.ledger import store as disk
from ddagent.raster.inspect import inspect_raster, inspect_vector
from ddagent.schemas.ledger import Artifact, ArtifactCache, ArtifactInput, Producer
from ddagent.schemas.session import InputRecord, Session
from ddagent.timeutil import utc_now_iso


def commit_outputs(session: Session, directory: Path, temp_root: Path, step: int,
                   tool_name: str, tool: ToolContract, raw: dict, args: dict,
                   inputs: list[InputRecord], registered: dict[str, Artifact]) -> tuple[list[Artifact], dict[str, str]]:
    """Validate ownership and existence only; full Q2–Q4 remain T08/T09."""
    source_root = session_directory(temp_root, session_dir_id(session.run_id, session.task_id, session.attempt_id))
    planned = []
    for key, spec in tool.outputs.items():
        value = raw.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError("missing output file")
        path = Path(value)
        if not path.is_absolute():
            raise ValueError("output file must be inside current bridge session")
        relative = path.relative_to(source_root)
        source = disk.child(source_root, *relative.parts)
        if not source.is_file() or source.stat().st_size == 0:
            raise ValueError("missing or empty output file")
        planned.append((key, spec, source))
    if len({str(src) for _, _, src in planned}) != len(planned):
        raise ValueError("output keys must identify distinct files")
    if not planned:
        return [], {}
    artifacts_parent = disk.child(directory, "artifacts")
    artifacts_parent.mkdir(exist_ok=True)
    destination = disk.child(artifacts_parent, call_id(step))
    if destination.exists():
        raise ValueError("call artifact directory already exists")
    destination.mkdir()
    moved: list[Path] = []
    records, mapping = [], {}
    sources = {r.handle: r for r in inputs} | registered
    used = [ArtifactInput(param=name, handle=value, sha256=sources[value].sha256)
            for name, value in args.items() if name in tool.params and
            tool.params[name].kind in {"image_in", "raster_in", "vector_in"}]
    try:
        for key, spec, source in planned:
            target = disk.child(destination, source.name)
            if target.exists():
                raise ValueError("output filename collision")
            # inspect_* returns with every GDAL/PIL handle closed.
            header = (inspect_raster(source) if spec.kind == "raster_mask" else
                      inspect_vector(source) if spec.kind == "vector" else None)
            size = source.stat().st_size
            disk.replace(source, target)
            moved.append(target)
            digest = sha256_file(target)
            grid = args.get(spec.grid_from) if spec.grid_from else None
            frame_source = sources.get(args.get(spec.frame_from or spec.grid_from))
            grid_source = sources.get(grid)
            if isinstance(grid_source, Artifact):
                grid = grid_source.grid_source
            handle = format_output_handle(step, key)
            inherited = frame_source.frame if frame_source else "unknown"
            frame = (inherited if spec.kind == "vector" else
                     f"world:{header.crs}" if header and header.crs else inherited)
            class_schema = raw.get(spec.class_schema_key) if spec.class_schema_key else None
            records.append(Artifact(
                handle=handle, key=f"{session.run_id}/{session.task_id}/{session.attempt_id}/{handle}",
                call_id=call_id(step), output_key=key, kind=spec.kind,
                producer=Producer(tool=tool_name, step_idx=step, category=tool.category), inputs=used,
                path=str(target), sha256=digest, format=header.format if header else target.suffix.lstrip("."),
                size_bytes=size, shape=[header.height, header.width] if header and header.width else None,
                dtype=header.dtype if header else None, value_set=None,
                class_schema={str(k): str(v) for k, v in class_schema.items()} if isinstance(class_schema, dict) else None,
                grid_source=grid, file_georeferenced=bool(header and header.crs), frame=frame,
                gsd_m=None, gsd_source=None, feature_count=header.feature_count if header else None,
                valid_empty=False, warnings=[], cache=ArtifactCache(hit=False, cache_key=None),
                created_at=utc_now_iso()))
            mapping[str(source)] = handle
            mapping[str(target)] = handle
        return records, mapping
    except BaseException:
        for path in moved:
            path.unlink(missing_ok=True)
        destination.rmdir()
        raise


def discard_outputs(records: list[Artifact], directory: Path) -> None:
    """Remove only files owned by this failed commit."""
    parents = set()
    for record in records:
        path = Path(record.path)
        relative = path.relative_to(directory)
        path = disk.child(directory, *relative.parts)
        path.unlink(missing_ok=True)
        parents.add(path.parent)
    for parent in sorted(parents):
        parent.rmdir()
