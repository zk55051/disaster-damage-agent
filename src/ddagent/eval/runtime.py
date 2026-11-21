"""Pinned, read-only DORA source execution in child processes only."""

import os
import platform
import subprocess
import sys
from pathlib import Path

from ddagent.hashing import sha256_file

DORA_COMMIT = "0463254facde24302fa4fef360975f6d1f195eee"
DORA_ROOT = Path(__file__).resolve().parents[3] / "third_party/DORA"


def source_provenance() -> dict:
    def git(*args):
        result = subprocess.run(["git", "-C", str(DORA_ROOT), *args], capture_output=True,
                                text=True, encoding="utf-8", timeout=30, check=True)
        return result.stdout.strip()

    if git("rev-parse", "HEAD") != DORA_COMMIT or git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("official evaluation requires the clean pinned DORA source")
    return {"dora_commit": DORA_COMMIT, "evaluation_module": str(DORA_ROOT / "dora/evaluation.py"),
            "evaluation_sha256": sha256_file(DORA_ROOT / "dora/evaluation.py"),
            "evaluate_script_sha256": sha256_file(DORA_ROOT / "scripts/evaluate.py"),
            "python_executable": sys.executable, "python_version": sys.version,
            "platform": platform.platform(),
            "execution": "unmodified pinned source via child-only PYTHONPATH; no GPU stack required"}


def child_environment(data_root: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", DORA_DATA=str(data_root.resolve()),
               PYTHONPATH=os.pathsep.join((str(DORA_ROOT), str(DORA_ROOT.parents[1] / "src"))))
    return env
