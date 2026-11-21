"""Filesystem safety and transactional publishing shared by data and prereg."""

import json
from pathlib import Path, PurePosixPath, PureWindowsPath

from ddagent.contracts.export import _publish
from ddagent.hashing import canonical_json


def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def json_bytes(value: object) -> bytes:
    return (canonical_json(value) + "\n").encode("utf-8")


def publish_files(documents: dict[Path, bytes]) -> None:
    for target in documents:
        target.parent.mkdir(parents=True, exist_ok=True)
    _publish(documents)


def safe_relative(value: str) -> Path:
    win = PureWindowsPath(value)
    posix = PurePosixPath(value.replace("\\", "/"))
    if not value or ":" in value or "\x00" in value or win.drive or win.root or posix.is_absolute() or ".." in posix.parts:
        raise ValueError("path must be relative and remain inside its root")
    return Path(*posix.parts)


def image_relative(value: str) -> Path:
    relative = safe_relative(value)
    return relative if relative.parts[0] in ("images", "checkpoints") else Path("images") / relative


def contained_path(root: Path, relative: str | Path) -> Path:
    root = root.resolve(strict=True)
    target = (root / safe_relative(str(relative))).resolve(strict=True)
    if not target.is_relative_to(root):
        raise ValueError("path escapes its root")
    return target
