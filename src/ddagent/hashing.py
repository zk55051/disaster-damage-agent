"""Canonical JSON and process-local SHA256 file caching (02 §1)."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path


def canonical_json(obj: object) -> str:
    """Serialize deterministically, rejecting all non-finite JSON numbers."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


@lru_cache(maxsize=256)
def _hash_file(resolved_path: Path, size: int, mtime_ns: int) -> str:
    return sha256_file_uncached(resolved_path)


def sha256_file_uncached(path: str | Path) -> str:
    """Stream bytes for integrity checks even when size and mtime were preserved."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: str | Path) -> str:
    """Hash in chunks; cache by resolved path, size and nanosecond mtime."""
    resolved = Path(path).resolve(strict=True)
    stat = resolved.stat()
    return _hash_file(resolved, stat.st_size, stat.st_mtime_ns)
