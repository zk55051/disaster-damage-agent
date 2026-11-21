"""Byte identities of fixed DORA inference.py; never apply a patch here."""

import difflib
import hashlib
from pathlib import Path

INFERENCE = Path("dora/tools/segmentation/inference.py")
# Canonical bytes from `git show 0463254:...`; W autocrlf checkout is also
# recognized by an exact, separately computed identity (no arbitrary rewrites).
NONE_SHA256 = "e73710d20880de5092d18efd0f9a73a3b4a01d1c1b80d890a01cdc675a9f7af8"
BATCH1_SHA256 = "68c1256917cb9c2f407e01d29e77e38b8baf102456f4bed3d331e5dcd8d440ca"
NONE_CRLF_SHA256 = "18258fe6a990bceaea58e53f8c925728964b275089eb61f3f497f59bcf1710fb"
BATCH1_CRLF_SHA256 = "c6e6595546bd4c623354472ff2ec95e9d8bcee5053cb65e825c1835cfc25c65a"


def patch_status(dora_root: str | Path) -> str:
    try:
        digest = hashlib.sha256((Path(dora_root) / INFERENCE).read_bytes()).hexdigest()
    except OSError:
        return "unknown"
    return {NONE_SHA256: "none", BATCH1_SHA256: "batch1", NONE_CRLF_SHA256: "none",
            BATCH1_CRLF_SHA256: "batch1"}.get(digest, "unknown")


def generate_batch1_patch(original: bytes) -> str:
    """Generate from the exact pinned bytes, editing only two default values."""
    if hashlib.sha256(original).hexdigest() not in {NONE_SHA256, NONE_CRLF_SHA256}:
        raise ValueError("batch1 patch requires the fixed original inference.py")
    original = original.replace(b"\r\n", b"\n")
    modified = original.replace(b"batch_size: int = 2", b"batch_size: int = 1")
    assert hashlib.sha256(modified).hexdigest() == BATCH1_SHA256
    return "".join(difflib.unified_diff(original.decode("utf-8").splitlines(keepends=True),
                                      modified.decode("utf-8").splitlines(keepends=True),
                                      fromfile="a/" + INFERENCE.as_posix(), tofile="b/" + INFERENCE.as_posix()))
