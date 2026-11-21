"""Patch only disposable copies. The real submodule is read-only."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from ddagent.dora_bridge.patch_status import (
    BATCH1_CRLF_SHA256,
    BATCH1_SHA256,
    INFERENCE,
    NONE_CRLF_SHA256,
    NONE_SHA256,
    generate_batch1_patch,
    patch_status,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("crlf", [True, False])
def test_patch_exact_bytes_three_states_and_apply_in_temporary_copy(tmp_path, crlf):
    source = (REPO / "third_party/DORA" / INFERENCE).read_bytes()
    original = source.replace(b"\r\n", b"\n")
    if crlf:
        original = original.replace(b"\n", b"\r\n")
    assert hashlib.sha256(original).hexdigest() == (NONE_CRLF_SHA256 if crlf else NONE_SHA256)
    target = tmp_path / INFERENCE
    target.parent.mkdir(parents=True)
    target.write_bytes(original)
    assert patch_status(tmp_path) == "none"
    patch = REPO / "patches/dora_batch1.patch"
    assert patch.read_text(encoding="utf-8") == generate_batch1_patch(original)
    removed = [line for line in patch.read_text().splitlines() if line.startswith("-") and not line.startswith("---")]
    added = [line for line in patch.read_text().splitlines() if line.startswith("+") and not line.startswith("+++")]
    assert len(removed) == len(added) == 2
    assert [x[1:].replace("batch_size: int = 2", "batch_size: int = 1") for x in removed] == [x[1:] for x in added]
    subprocess.run(["git", "init", str(tmp_path)], capture_output=True, check=True)
    subprocess.run(["git", "config", "core.autocrlf", "true" if crlf else "false"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", INFERENCE.as_posix()], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(["git", "apply", str(patch)], cwd=tmp_path, capture_output=True, check=True)
    assert patch_status(tmp_path) == "batch1"
    assert hashlib.sha256(target.read_bytes()).hexdigest() == (BATCH1_CRLF_SHA256 if crlf else BATCH1_SHA256)
    target.write_bytes(target.read_bytes() + b"# unknown\n")
    assert patch_status(tmp_path) == "unknown"
    with pytest.raises(ValueError):
        generate_batch1_patch(target.read_bytes())
    assert patch_status(tmp_path / "absent") == "unknown"
    assert (REPO / "third_party/DORA" / INFERENCE).read_bytes() == source


def test_cli_patch_status():
    result = subprocess.run([sys.executable, "-m", "ddagent", "dora", "patch-status"], cwd=REPO,
                             capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert result.returncode == 0 and '"status":"none"' in result.stdout
