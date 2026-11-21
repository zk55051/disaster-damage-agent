"""Only images/checkpoints enter a verified public root; failures leave no marker."""

import errno
import json
import os

import pytest


def test_root_hardlinks_and_manifest_integrity(mini_data, tmp_path):
    from ddagent.data.roots import build_public_root, verify_public_root

    target = tmp_path / "public"
    build_public_root(mini_data, target)
    assert verify_public_root(target)
    assert not (target / "tasks").exists()
    assert os.path.samefile(mini_data / "images/synthetic/pre.tif", target / "images/synthetic/pre.tif")
    marker = json.loads((target / ".ddagent_public_root.json").read_text(encoding="utf-8"))
    assert marker["source"] == str(mini_data.resolve())
    (target / "tasks").mkdir()
    with pytest.raises(ValueError, match="tasks"):
        verify_public_root(target)


def test_cross_device_copy_and_other_link_errors(mini_data, tmp_path, monkeypatch, caplog):
    from ddagent.data.roots import build_public_root, verify_public_root

    def cross_device(*args):
        raise OSError(errno.EXDEV, "synthetic cross-device")

    monkeypatch.setattr(os, "link", cross_device)
    target = tmp_path / "copied"
    build_public_root(mini_data, target)
    assert verify_public_root(target) and "copy" in caplog.text
    assert not os.path.samefile(mini_data / "images/synthetic/pre.tif", target / "images/synthetic/pre.tif")

    def denied(*args):
        raise PermissionError("synthetic link failure")

    monkeypatch.setattr(os, "link", denied)
    with pytest.raises(PermissionError):
        build_public_root(mini_data, tmp_path / "failed")
    assert not (tmp_path / "failed").exists()
    assert not list(tmp_path.glob(".failed.*"))


def test_existing_overlap_and_corrupt_roots(mini_data, tmp_path):
    from ddagent.data.roots import build_public_root, verify_public_root

    for target in (mini_data, mini_data / "public", mini_data.parent):
        with pytest.raises(ValueError):
            build_public_root(mini_data, target)
    existing = tmp_path / "existing"
    (existing / "tasks").mkdir(parents=True)
    with pytest.raises(ValueError):
        build_public_root(mini_data, existing)
    target = tmp_path / "public"
    build_public_root(mini_data, target)
    (target / "images/synthetic/pre.tif").unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        verify_public_root(target)


@pytest.mark.parametrize("internal", [False, True])
def test_directory_junction_never_traversed(mini_data, tmp_path, internal):
    """Exercise real Windows junction semantics without reading any task files."""
    import subprocess
    import sys

    from ddagent.data.roots import build_public_root

    outside = (mini_data if internal else tmp_path) / "synthetic_private"
    outside.mkdir()
    (outside / "synthetic.txt").write_text("synthetic", encoding="utf-8")
    linked = mini_data / "images/synthetic/link"
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(linked), str(outside)],
                       check=True, capture_output=True)
    else:
        linked.symlink_to(outside, target_is_directory=True)
    try:
        with pytest.raises(ValueError, match="linked|link|escapes"):
            build_public_root(mini_data, tmp_path / "public_linked")
    finally:
        if sys.platform == "win32":
            linked.rmdir()  # Remove junction itself, never its target.
        else:
            linked.unlink()


@pytest.mark.parametrize("missing", ["source", "generated_at"])
def test_incomplete_marker_rejected(mini_data, tmp_path, missing):
    from ddagent.data.roots import MARKER, build_public_root, verify_public_root

    target = tmp_path / "public"
    build_public_root(mini_data, target)
    marker = json.loads((target / MARKER).read_text(encoding="utf-8"))
    del marker[missing]
    (target / MARKER).write_text(json.dumps(marker), encoding="utf-8")
    with pytest.raises(ValueError, match="marker"):
        verify_public_root(target)
