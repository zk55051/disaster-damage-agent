"""Strict startup selfcheck is tested in new interpreters, never by clearing imports."""

import ast
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("failure,message", [
    ("clean", ""), ("tasks", "contains tasks"), ("gold", "within data_full or gold_root"),
    ("full", "within data_full or gold_root"), ("eval", "imported eval or data.gold"),
    ("gold_import", "imported eval or data.gold"),
])
def test_selfcheck_in_clean_process(gateway_case, failure, message):
    c = gateway_case
    code = """
import sys
from pathlib import Path
from ddagent.config import load_gateway, load_paths
from ddagent.gateway.selfcheck import selfcheck
cfg = load_gateway(sys.argv[1])
paths = load_paths(cfg.paths_config)
failure = sys.argv[2]
if failure == "tasks":
    (paths.data_public / "tasks").mkdir()
elif failure in {"gold", "full"}:
    paths.bridge_tmp = getattr(paths, "gold_root" if failure == "gold" else "data_full") / "nested"
elif failure == "eval":
    import ddagent.eval
elif failure == "gold_import":
    import ddagent.data.gold
selfcheck(cfg, paths)
print("selfcheck passed")
"""
    result = subprocess.run([sys.executable, "-B", "-c", code, str(c.config.paths_config.parent / "gateway.yaml"),
                             failure], capture_output=True, text=True, encoding="utf-8",
                            env={**os.environ, "PYTHONUTF8": "1"}, timeout=30)
    assert (result.returncode == 0) == (failure == "clean"), result.stderr
    assert message in (result.stderr if failure != "clean" else result.stdout)


def test_gateway_transitive_import_graph_has_no_gold():
    root = REPO / "src"
    pending, visited = ["ddagent.gateway.app"], set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        assert not (name == "ddagent.eval" or name.startswith("ddagent.eval.") or
                    name == "ddagent.data.gold")
        path = root.joinpath(*name.split(".")).with_suffix(".py")
        if not path.exists():
            path = root.joinpath(*name.split("."), "__init__.py")
        if not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                pending.extend(alias.name for alias in node.names if alias.name.startswith("ddagent"))
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("ddagent"):
                pending.append(node.module)
                pending.extend(node.module + "." + alias.name for alias in node.names)
    assert "ddagent.prereg.verify" in visited and "ddagent.data.public_manifest" not in visited


@pytest.mark.parametrize("mode", ["lifecycle", "partial", "cache", "recovery"])
def test_lifespan_cleanup_and_fresh_imports(gateway_case, mode):
    c = gateway_case
    env = {**os.environ, "DDA_AGENT_TOKEN": secrets.token_urlsafe(48),
           "DDA_ADMIN_TOKEN": secrets.token_urlsafe(48), "DDA_SIGNING_SECRET": secrets.token_urlsafe(48),
           "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, "-B", str(REPO / "tests/helpers/gateway_synthetic.py"),
                             mode, str(c.config.paths_config.parent / "gateway.yaml")],
                            env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["stopped"] is True


def test_cache_index_and_ledger_recovery_in_clean_app_process(tmp_path):
    env = {**os.environ, "DDA_AGENT_TOKEN": secrets.token_urlsafe(48),
           "DDA_ADMIN_TOKEN": secrets.token_urlsafe(48), "DDA_SIGNING_SECRET": secrets.token_urlsafe(48),
           "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    helper = str(REPO / "tests/helpers/gateway_synthetic.py")
    setup = subprocess.run([sys.executable, "-B", helper, "setup", str(tmp_path / "gateway"), "--checkpoint"],
                           env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert setup.returncode == 0, setup.stderr
    result = subprocess.run([sys.executable, "-B", helper, "cache_recovery", setup.stdout.strip()],
                            env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["isolated_imports"]
