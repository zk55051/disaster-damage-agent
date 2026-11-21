"""Build a resource-only root, publishing its marker only after complete success."""

import errno
import logging
import os
import shutil
import tempfile
from pathlib import Path

from ddagent.contracts.export import _replace
from ddagent.data.io import contained_path, json_bytes, read_json
from ddagent.hashing import canonical_json as canonical
from ddagent.hashing import sha256_file, sha256_text
from ddagent.timeutil import parse_iso, utc_now_iso

MARKER = ".ddagent_public_root.json"
logger = logging.getLogger(__name__)


def _manifest(root: Path) -> list[dict]:
    files = []
    root = root.resolve(strict=True)

    def is_link(path: Path) -> bool:
        # Python 3.11 is_symlink does not identify Windows junctions. Reject
        # name-surrogate reparse points before descending (cloud files are not
        # name surrogates and remain supported in the OneDrive workspace).
        return path.is_symlink() or bool(getattr(path.lstat(), "st_reparse_tag", 0) & 0x20000000)

    def walk(directory: Path):
        if is_link(directory) or not directory.resolve().is_relative_to(root):
            raise ValueError("resource directory is linked or escapes root")
        for path in sorted(directory.iterdir()):
            if is_link(path) or not path.resolve().is_relative_to(root):
                raise ValueError("resource path escapes root or is a link")
            if path.is_dir():
                yield from walk(path)
            elif path.is_file():
                yield {"path": path.relative_to(root).as_posix(), "size": path.stat().st_size,
                       "sha256": sha256_file(path)}

    for resource in ("images", "checkpoints"):
        directory = root / resource
        if not directory.is_dir():
            raise ValueError("resource directory missing or linked")
        files.extend(walk(directory))
    return files


def build_public_root(data_full: str | Path, data_public: str | Path) -> dict:
    source = Path(data_full).resolve(strict=True)
    target = Path(data_public).resolve()
    if source.is_relative_to(target) or target.is_relative_to(source):
        raise ValueError("source and target roots overlap")
    if target.exists():
        raise ValueError("public root target already exists")
    manifest = _manifest(source)  # Never traverse tasks or other source directories.
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent)).resolve()
    try:
        for resource in ("images", "checkpoints"):
            (staging / resource).mkdir()
        for item in manifest:
            src = contained_path(source, item["path"])
            dst = staging / item["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(src, dst)
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
                logger.warning("cross-device hardlink unavailable; copy resource file")
                shutil.copy2(src, dst)
        marker = {"source": str(source), "manifest": manifest,
                  "manifest_sha256": sha256_text(canonical(manifest)), "generated_at": utc_now_iso()}
        (staging / MARKER).write_bytes(json_bytes(marker))
        verify_public_root(staging)
        if target.exists():
            raise ValueError("public root target appeared during build")
        _replace(staging, target)
        return marker
    finally:
        if staging.exists():
            if staging.parent != target.parent.resolve() or not staging.name.startswith(f".{target.name}."):
                raise ValueError("refusing cleanup outside staging parent")
            shutil.rmtree(staging)


def verify_public_root(path: str | Path) -> bool:
    root = Path(path).resolve(strict=True)
    if (root / "tasks").exists():
        raise ValueError("public root contains tasks")
    if {p.name for p in root.iterdir()} != {"images", "checkpoints", MARKER}:
        raise ValueError("public root has missing or unexpected entries")
    marker = read_json(root / MARKER)
    if (not isinstance(marker, dict) or not isinstance(marker.get("source"), str)
            or not Path(marker["source"]).is_absolute() or not isinstance(marker.get("generated_at"), str)
            or not marker["generated_at"].endswith("Z")):
        raise ValueError("public root marker is incomplete")
    try:
        parse_iso(marker["generated_at"])
    except ValueError:
        raise ValueError("public root marker has invalid UTC timestamp") from None
    manifest = _manifest(root)
    if marker.get("manifest") != manifest or marker.get("manifest_sha256") != sha256_text(canonical(manifest)):
        raise ValueError("public root manifest mismatch")
    return True
