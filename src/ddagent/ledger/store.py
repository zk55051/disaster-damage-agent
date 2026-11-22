"""Closed-file, durable writes and unaliased ledger paths."""

import os
import tempfile
import time
from pathlib import Path

from ddagent.data.io import json_bytes
from ddagent.dora_bridge.paths import safe_leaf, unaliased_child
from ddagent.hashing import sha256_file


class CommitError(OSError):
    """A batch failed; chained cause/notes are internal diagnostics only."""


def commit_outputs(directory: Path, call_id: str, files: list[Path]) -> list[Path]:
    """Publish closed files as one batch; restore moved sources on failure."""
    destination = child(directory, "artifacts", call_id)
    moved: list[tuple[Path, Path]] = []
    created = False
    try:
        if destination.exists():
            raise ValueError("call artifact directory already exists")
        if len({p.name for p in files}) != len(files):
            raise ValueError("output filename collision")
        destination.parent.mkdir(exist_ok=True)
        destination.mkdir()
        created = True
        for source in files:
            target = child(destination, source.name)
            replace(source, target)
            moved.append((source, target))
            sha256_file(target)
        return [target for _, target in moved]
    except (OSError, ValueError) as exc:
        error = CommitError(f"output commit failed: {exc}")
        for source, target in reversed(moved):
            try:
                replace(target, source)
            except OSError as rollback:
                error.add_note(f"rollback failed: {rollback}")
                target.unlink(missing_ok=True)
        if created:
            destination.rmdir()
        raise error from exc


def child(root: Path, *names: str) -> Path:
    for name in names:
        safe_leaf(name)
        root = unaliased_child(root, name)
    return root


def replace(src: Path, dst: Path) -> None:
    for attempt in range(4):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(.2)


def write_json(path: Path, value: object) -> None:
    write_bytes(path, json_bytes(value))


def write_bytes(path: Path, payload: bytes) -> None:
    """Atomically publish already-serialized bytes with a closed source handle."""
    path = child(path.parent, path.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ledger-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def append_jsonl(path: Path, value: object) -> None:
    """Roll back a partial append, including a failed flush/fsync."""
    path = child(path.parent, path.name)
    payload = json_bytes(value)
    with path.open("a+b") as stream:
        offset = stream.tell()
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.seek(offset)
            stream.truncate()
            stream.flush()
            raise


def truncate_jsonl(path: Path, offset: int) -> None:
    with child(path.parent, path.name).open("r+b") as stream:
        stream.truncate(offset)
        stream.flush()
        os.fsync(stream.fileno())
