"""Selfcheck runs in a clean process with no evaluation imports."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("mode", ["disabled", "succeeded", "failed"])
def test_new_app_storage_and_warmup_health(tmp_path, mode):
    result = subprocess.run([sys.executable, "-B", "-m", "tests.helpers.deploy_lifecycle", str(tmp_path / "fresh"), mode],
        cwd=ROOT, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True,
        text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "fresh app readiness passed: " + mode in result.stdout
