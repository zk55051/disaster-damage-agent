"""Closed-file, durable writes and unaliased ledger paths."""

import os
import tempfile
import time
from pathlib import Path

from ddagent.data.io import json_bytes
from ddagent.dora_bridge.paths import safe_leaf, unaliased_child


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
    path = child(path.parent, path.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ledger-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(json_bytes(value))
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
