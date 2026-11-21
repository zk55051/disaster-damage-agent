"""Read-only T00 environment diagnostics, independent of T01 EnvSnapshot."""

import json
import platform
import re
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path
from typing import Any

from ddagent import __version__
from ddagent.config import load_paths

EXPECTED_DORA_COMMIT = "0463254facde24302fa4fef360975f6d1f195eee"
KEY_PACKAGES = (
    "pydantic",
    "starlette",
    "uvicorn",
    "mcp",
    "openai",
    "httpx",
    "numpy",
    "rasterio",
    "shapely",
    "geopandas",
    "pyproj",
    "pillow",
    "jinja2",
    "psutil",
)
_PIN = re.compile(r"^([\w.-]+)==([^\s;]+)")
_PROBE_PREFIX = "__DDAGENT_PROBE__"
# Third-party imports run out of process: native output, warnings and crashes
# must never corrupt `doctor --json` stdout or terminate the doctor itself.
_PROBE_CODE = """
import importlib
import json
import sys

result = {}
try:
    kind = sys.argv[1]
    if kind == "dora":
        importlib.import_module("dora")
        result = {"importable": True}
    elif kind == "torch":
        torch = importlib.import_module("torch")
        available = bool(torch.cuda.is_available())
        result = {
            "installed": True,
            "version": str(torch.__version__),
            "cuda_available": available,
            "arch_list": list(torch.cuda.get_arch_list()),
            "gpu_names": [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())]
                         if available else [],
        }
    elif kind == "nvml":
        nvml = importlib.import_module("pynvml")
        nvml.nvmlInit()
        try:
            result = {"available": True, "device_count": nvml.nvmlDeviceGetCount()}
        finally:
            nvml.nvmlShutdown()
except Exception as exc:
    result = {"error": type(exc).__name__}
print("__DDAGENT_PROBE__" + json.dumps(result), flush=True)
"""


def _git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _package_check(root: Path, warnings: list[str]) -> dict[str, Any]:
    versions = {name: _version(name) for name in KEY_PACKAGES}
    expected: dict[str, str] = {}
    try:
        lines = (root / "third_party/DORA/requirements.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        warnings.append("DORA requirements unavailable; locked versions could not be checked.")
    else:
        for line in lines:
            if match := _PIN.match(line.strip()):
                expected[_normalize(match[1])] = match[2]
    # Also check all project direct overlaps, not just the displayed key packages.
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        dependencies = project["project"]["dependencies"]
    except (OSError, ValueError, KeyError):
        warnings.append("Project dependency metadata unavailable; checking key packages only.")
        dependencies = []
    for dependency in dependencies:
        if match := _PIN.match(dependency):
            name = _normalize(match[1])
            if name in expected:
                versions.setdefault(name, _version(name))
    missing = sorted(name for name, version in versions.items() if version is None)
    mismatches = [
        {"package": name, "installed": version, "expected": expected[name]}
        for name, version in sorted(versions.items())
        if version is not None and name in expected and version != expected[name]
    ]
    if missing:
        warnings.append("Packages not installed: " + ", ".join(missing))
    if mismatches:
        warnings.append("Installed package versions differ from DORA locks.")
    return {
        "name": "packages",
        "versions": versions,
        "locked_versions": {name: expected[name] for name in sorted(versions) if name in expected},
        "missing": missing,
        "mismatches": mismatches,
    }


def _probe(kind: str) -> dict[str, Any]:
    try:
        result = subprocess.run(
            [sys.executable, "-c", _PROBE_CODE, kind],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": type(exc).__name__}
    if result.returncode != 0:
        return {"error": "ProbeProcessFailed"}
    for line in reversed(result.stdout.splitlines()):
        if line.startswith(_PROBE_PREFIX):
            try:
                value = json.loads(line[len(_PROBE_PREFIX) :])
            except ValueError:
                break
            if isinstance(value, dict):
                return value
    return {"error": "InvalidProbeOutput"}


def _paths_check(root: Path, warnings: list[str]) -> dict[str, Any]:
    config_path = root / "configs/paths.yaml"
    if not config_path.is_file():
        warnings.append("configs/paths.yaml absent; data root checks skipped.")
        return {"name": "paths", "configured": False, "roots": None, "public_has_tasks": None}
    try:
        paths = load_paths(config_path)
    except (OSError, ValueError):
        # Validation errors can contain secrets supplied via environment variables.
        warnings.append("configs/paths.yaml could not be loaded; data root checks skipped.")
        return {"name": "paths", "configured": True, "roots": None, "public_has_tasks": None}
    roots = {}
    for name in (
        "data_full",
        "data_public",
        "gold_root",
        "public_tasks",
        "runs_root",
        "cache_root",
        "bridge_tmp",
        "eval_root",
        "artifacts",
    ):
        path = getattr(paths, name)
        path = path if path.is_absolute() else root / path
        # Existence only: never enumerate tasks, gold or dataset contents.
        roots[name] = path.is_dir()
    public = paths.data_public
    public = public if public.is_absolute() else root / public
    has_tasks = (public / "tasks").exists()
    if not all(roots.values()):
        warnings.append("Some configured data/output roots do not exist.")
    if has_tasks:
        warnings.append("data_public contains tasks; data isolation is violated.")
    return {"name": "paths", "configured": True, "roots": roots, "public_has_tasks": has_tasks}


def collect_diagnostics(root: Path | None = None) -> dict[str, Any]:
    """Inspect environment without loading real tasks, weights or credentials."""
    root = root.resolve() if root is not None else Path(__file__).resolve().parents[2]
    warnings: list[str] = []
    python = {
        "name": "python",
        "version": platform.python_version(),
        "platform": platform.platform(),
        "supported": sys.version_info[:2] == (3, 11),
    }
    if not python["supported"]:
        warnings.append("Expected Python 3.11.")
    commit = _git(root, "rev-parse", "HEAD")
    status = _git(root, "status", "--porcelain=v1", "--untracked-files=normal")
    repository = {
        "name": "repository",
        "ddagent_version": __version__,
        "commit": commit,
        "clean": status == "" if status is not None else None,
    }
    if commit is None or status is None:
        warnings.append("Git repository metadata unavailable.")
    packages = _package_check(root, warnings)
    dora_root = root / "third_party/DORA"
    exists = dora_root.is_dir()
    dora_commit = _git(dora_root, "rev-parse", "HEAD") if (dora_root / ".git").exists() else None
    dora_status = _git(dora_root, "status", "--porcelain=v1") if (dora_root / ".git").exists() else None
    dora_import = _probe("dora")
    dora = {
        "name": "dora",
        "exists": exists,
        "commit": dora_commit,
        "expected_commit": EXPECTED_DORA_COMMIT,
        "commit_matches": dora_commit == EXPECTED_DORA_COMMIT,
        "worktree_clean": dora_status == "" if dora_status is not None else None,
        "importable": dora_import.get("importable", False),
        "import_error": dora_import.get("error"),
    }
    if not dora["commit_matches"]:
        warnings.append("DORA commit missing, unverifiable or different from the required commit.")
    if dora["worktree_clean"] is False:
        warnings.append("DORA worktree differs from its commit; inspect patches before full-environment validation.")
    if not dora["importable"]:
        warnings.append("DORA import unavailable: " + str(dora["import_error"]))
    # Inspect installed metadata before probing: no torch import when absent.
    torch_version = _version("torch")
    torch: dict[str, Any] = {
        "name": "torch",
        "installed": torch_version is not None,
        "version": torch_version,
        "cuda_available": None,
        "arch_list": None,
        "gpu_names": [],
    }
    if torch_version is not None:
        torch.update(_probe("torch"))
        if "error" in torch:
            warnings.append("Torch probe failed: " + torch["error"])
        elif not torch["cuda_available"]:
            warnings.append("Torch CUDA unavailable.")
    else:
        warnings.append("Torch not installed; CUDA and GPU checks skipped.")
    nvml = {"name": "nvml", "available": False, **_probe("nvml")}
    if not nvml["available"]:
        warnings.append("NVML unavailable: " + str(nvml.get("error")))
    paths = _paths_check(root, warnings)
    ok = bool(dora["commit_matches"] and not packages["mismatches"] and not paths["public_has_tasks"])
    return {
        "ok": ok,
        "checks": [python, repository, packages, dora, torch, nvml, paths],
        "warnings": warnings,
    }
