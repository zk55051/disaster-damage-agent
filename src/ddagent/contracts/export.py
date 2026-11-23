"""Validate both contract documents, then publish closed UTF-8/LF files."""

import os
import tempfile
import time
from pathlib import Path

from ddagent.contracts.extract import extract_dora
from ddagent.contracts.loader import Contracts
from ddagent.contracts.merge import load_overrides, load_whitelist, merge_contracts
from ddagent.hashing import canonical_json
from ddagent.schemas.tool_contracts import DoraToolsSchema


def _replace(src: Path, dst: Path) -> None:
    for attempt in range(4):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.2)


def _stage(target: Path, content: bytes) -> Path:
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.",
                                     suffix=".tmp", delete=False) as stream:
        path = Path(stream.name)
        try:
            stream.write(content)
        except OSError:
            stream.close()
            path.unlink(missing_ok=True)
            raise
    return path


def _publish(documents: dict[Path, bytes]) -> None:
    old = {}
    for path in documents:
        if path.is_dir():
            raise IsADirectoryError(f"output is a directory: {path}")
        old[path] = path.read_bytes() if path.exists() else None
    staged: dict[Path, Path] = {}
    published = []
    try:
        for path, content in documents.items():
            staged[path] = _stage(path, content)
        for path, temporary in staged.items():
            _replace(temporary, path)
            published.append(path)
    except OSError as exc:
        for path in reversed(published):
            try:
                if old[path] is None:
                    path.unlink()
                else:
                    backup = _stage(path, old[path])
                    try:
                        _replace(backup, path)
                    finally:
                        backup.unlink(missing_ok=True)
            except OSError as rollback_error:
                exc.add_note(f"rollback failed for {path}: {rollback_error}")
        raise
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)


def export_contracts(
    project_root: str | Path, *, whitelist_path: str | Path | None = None,
    overrides_path: str | Path | None = None, output_dir: str | Path | None = None,
) -> tuple[DoraToolsSchema, Contracts]:
    """A missing default whitelist selects initial; an explicit path must exist."""
    root = Path(project_root)
    schema = extract_dora(root / "third_party/DORA")
    override_file = Path(overrides_path) if overrides_path is not None else Path("configs/tool_contracts.overrides.yaml")
    overrides = load_overrides(override_file if override_file.is_absolute() else root / override_file)
    destination = Path(output_dir) if output_dir is not None else root / "configs"
    if output_dir is not None and not destination.is_absolute():
        destination = root / destination
    if overrides.version == 2 and (output_dir is None or destination.resolve() == (root / "configs").resolve()):
        raise ValueError("v2 requires a separate output directory; legacy contracts are preserved")
    default = root / "configs/tool_whitelist.json"
    selected = Path(whitelist_path) if whitelist_path is not None else default
    whitelist = None
    if whitelist_path is not None or selected.exists():
        try:
            whitelist = load_whitelist(selected)
        except (OSError, ValueError) as exc:
            raise ValueError(f"whitelist {selected}: {exc}") from exc
    contracts = merge_contracts(schema, overrides, whitelist)
    # All validation and JSON serialization finish before touching either output.
    documents = {
        destination / "dora_tools_schema.json": (canonical_json(schema.model_dump(mode="json")) + "\n").encode(),
        destination / "tool_contracts.json": (canonical_json(contracts.model_dump(mode="json")) + "\n").encode(),
    }
    destination.mkdir(parents=True, exist_ok=True)
    _publish(documents)
    return schema, contracts
