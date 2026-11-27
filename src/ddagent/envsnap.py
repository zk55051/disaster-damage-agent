"""Cached environment receipts without importing torch or initializing CUDA."""

import ast
import importlib.metadata
import platform
import subprocess
import sys
from pathlib import Path

from ddagent.dora_bridge.patch_status import patch_status
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.schemas.replay import EnvSnapshot


def _command(args: list[str], root: Path) -> str | None:
    try:
        result = subprocess.run(args, cwd=root, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=20, check=False)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


class EnvironmentCollector:
    def __init__(self, store, contracts):
        self.store, self.contracts, self.cached = store, contracts, None

    def get_for_session(self, directory: Path, project_root: Path | None = None) -> EnvSnapshot:
        from ddagent.data.io import read_json
        from ddagent.prereg.selection import identity, select

        snapshot = self.get()
        binding_file = directory / "preregistration_binding.json"
        path = self.store.paths.preregistration
        if binding_file.exists():
            binding = read_json(binding_file)
            root = project_root or self.store.project_root
            path = select(root, path, binding["path"])
            if identity(root, path) != binding:
                raise ValueError("session registration changed since creation")
        # Machine/protocol collection is cached; this per-session identity never is.
        snapshot.preregistration_sha256 = sha256_file_uncached(path) if path.is_file() else None
        return snapshot

    def get(self) -> EnvSnapshot:
        if self.cached is not None:
            return self.cached.model_copy(deep=True)
        store, contracts = self.store, self.contracts
        root, paths, config = store.project_root, store.paths, store.gateway
        dora = root / "third_party/DORA"
        commit = _command(["git", "rev-parse", "HEAD"], root)
        status = _command(["git", "status", "--porcelain"], root)
        freeze = _command([sys.executable, "-m", "pip", "freeze"], root)
        patch = patch_status(dora)
        if commit is None or status is None or freeze is None or patch == "unknown":
            # These fields are non-nullable in the frozen schema. Never invent
            # a digest/clean state or claim an unknown patch is the original.
            raise ValueError("required environment provenance is unavailable")
        cuda, torch_version = None, None
        try:
            distribution = importlib.metadata.distribution("torch")
            torch_version = distribution.version
            tree = ast.parse(Path(distribution.locate_file("torch/version.py")).read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "cuda":
                    cuda = ast.literal_eval(node.value)
        except (importlib.metadata.PackageNotFoundError, OSError, ValueError, SyntaxError):
            pass
        gpu = _command(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"], root)
        gpu_name, driver = (gpu.splitlines()[0].rsplit(",", 1) if gpu and "," in gpu else (None, None))
        checkpoints = {}
        for name in sorted({t.checkpoint for t in contracts.tools.values() if t.checkpoint}):
            from ddagent.ledger.store import child
            file = child(paths.data_public, "checkpoints", name)
            if file.is_file():
                checkpoints[name] = sha256_file_uncached(file)
        if config.product:
            from ddagent.product.conversation import PRODUCT_INSTRUCTIONS
            prompt_hash = sha256_text(PRODUCT_INSTRUCTIONS)
        else:
            prompts = {p.relative_to(root).as_posix(): sha256_file_uncached(p)
                       for p in sorted((root / "prompts/runtime").rglob("*")) if p.is_file()}
            prompt_hash = sha256_text(canonical_json(prompts))
        # Hash the actual effective configuration/contracts/whitelist, including
        # initial whitelist mode; these values remain available without YAML copies.
        self.cached = EnvSnapshot(ddagent_git_commit=commit, ddagent_dirty=bool(status),
            dora_commit=contracts.dora_commit, dora_inference_patch=patch,
            python=platform.python_version(), platform=platform.platform(), torch=torch_version, cuda=cuda,
            driver=driver.strip() if driver else None, gpu_name=gpu_name.strip() if gpu_name else None,
            checkpoints=checkpoints, pip_freeze_sha256=sha256_text(freeze),
            gateway_config_sha256=sha256_text(canonical_json(config.model_dump(mode="json"))),
            contracts_sha256=contracts.contracts_sha256,
            whitelist_sha256=sha256_text(canonical_json(contracts.whitelist.model_dump(mode="json")
                if contracts.whitelist else sorted(contracts.tools))),
            runtime_prompts_sha256=prompt_hash,
            preregistration_sha256=sha256_file_uncached(paths.preregistration)
                if paths.preregistration.is_file() else None)
        return self.cached.model_copy(deep=True)
