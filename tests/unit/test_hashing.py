"""Canonical JSON and file cache behavior using temporary synthetic files."""

import hashlib
import os
from pathlib import Path

import pytest

from ddagent.hashing import canonical_json, sha256_bytes, sha256_file, sha256_text


def test_canonical_json_order_unicode_and_compactness():
    first = {"b": [1, {"z": "灾后", "a": 2}], "a": 1.25}
    second = {"a": 1.25, "b": [1, {"a": 2, "z": "灾后"}]}
    assert canonical_json(first) == canonical_json(second) == '{"a":1.25,"b":[1,{"a":2,"z":"灾后"}]}'


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_canonical_json_rejects_nonfinite(value):
    with pytest.raises(ValueError):
        canonical_json({"nested": [value]})


def test_sha256_utf8():
    assert sha256_bytes(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert sha256_text("灾后") == hashlib.sha256("灾后".encode()).hexdigest()


def test_file_hash_cache_and_invalidation(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.bin"
    original = b"a" * (1024 * 1024 + 7)
    path.write_bytes(original)
    first = sha256_file(path)
    assert first == hashlib.sha256(original).hexdigest()
    real_open = Path.open

    def no_read(*args, **kwargs):
        raise AssertionError("unchanged file must use the cache")

    with monkeypatch.context() as cached:
        cached.setattr(Path, "open", no_read)
        assert sha256_file(path.parent / "." / path.name) == first
    assert Path.open is real_open
    # Same size, changed mtime: cannot accidentally pass using size alone.
    old_stat = path.stat()
    replacement = b"b" * len(original)
    path.write_bytes(replacement)
    os.utime(path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns + 2_000_000_000))
    assert sha256_file(path) == hashlib.sha256(replacement).hexdigest() != first
    # Changed size with the same mtime: both parts of the cache key matter.
    current_stat = path.stat()
    path.write_bytes(b"c")
    os.utime(path, ns=(current_stat.st_atime_ns, current_stat.st_mtime_ns))
    assert sha256_file(path) == hashlib.sha256(b"c").hexdigest()


def test_missing_file_is_not_silenced(tmp_path):
    with pytest.raises(FileNotFoundError):
        sha256_file(tmp_path / "absent.bin")
