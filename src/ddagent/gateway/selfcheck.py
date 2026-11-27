"""Fail closed before opening a Bridge or reading runtime data."""

import sys
from pathlib import Path

from ddagent.config import GatewayConfig, PathsConfig
from ddagent.data.roots import verify_public_root


def selfcheck(gateway: GatewayConfig, paths: PathsConfig) -> None:
    if gateway.product:
        from ddagent.product.settings import validate_product
        validate_product(gateway, paths)
    forbidden = ("ddagent.eval", "ddagent.data.gold")
    if any(name == prefix or name.startswith(prefix + ".") for name in sys.modules for prefix in forbidden):
        raise RuntimeError("gateway process imported eval or data.gold")
    # data_full/gold_root are DENY roots, eval_root is offline-only. They are
    # configuration references, never opened or traversed by this check.
    denied = [paths.data_full.resolve(), paths.gold_root.resolve()]
    runtime = [getattr(paths, key) for key in
               ("data_public", "public_tasks", "runs_root", "cache_root", "bridge_tmp",
                "artifacts", "event_split", "preregistration")]
    runtime += [gateway.paths_config, gateway.contracts, gateway.whitelist, gateway.logging.dir]
    for value in runtime:
        if any(Path(value).resolve().is_relative_to(root) for root in denied):
            raise RuntimeError("gateway runtime path lies within data_full or gold_root")
    if (paths.data_public / "tasks").exists() or (paths.data_public / "tasks").is_symlink():
        raise RuntimeError("data_public contains tasks")
    if gateway.product:
        # In case mode this directory supplies only the registered optical
        # checkpoint. Intake checks its marker and digest, and StdioBridge
        # verifies each complete case root before starting its processes.
        return
    try:
        verify_public_root(paths.data_public)
    except (OSError, ValueError) as exc:
        raise RuntimeError("data_public resource root failed verification") from exc
