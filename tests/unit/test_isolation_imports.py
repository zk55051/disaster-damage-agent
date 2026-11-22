"""All protected entry points and their local transitive imports stay gold-free."""

import ast
import importlib.util
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FORBIDDEN = ("ddagent.eval", "ddagent.data.gold")
PROTECTED = ("gateway", "guards", "ledger", "dora_bridge", "agent", "agentarts", "faults")


def imported_modules(source: str, module: str, *, package: bool = False) -> set[str]:
    tree = ast.parse(source)
    context = module if package else module.rpartition(".")[0]
    result, libraries, functions = set(), {"importlib"}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            result.update(alias.name for alias in node.names)
            libraries.update(alias.asname or alias.name for alias in node.names if alias.name == "importlib")
        elif isinstance(node, ast.ImportFrom):
            name = "." * node.level + (node.module or "")
            base = importlib.util.resolve_name(name, context) if node.level else name
            result.add(base)
            result.update(base + "." + alias.name for alias in node.names if alias.name != "*")
            if base == "importlib":
                functions.update(alias.asname or alias.name for alias in node.names if alias.name == "import_module")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dynamic = ((isinstance(node.func, ast.Attribute) and node.func.attr == "import_module"
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in libraries) or
                   (isinstance(node.func, ast.Name) and node.func.id in functions | {"__import__"}))
        if not dynamic:
            continue
        value = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "name"), None)
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        target = value.value
        if target.startswith("."):
            arg = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "package"), None)
            relative = arg.value if isinstance(arg, ast.Constant) else context
            target = importlib.util.resolve_name(target, relative)
        result.add(target)
    return result


def graph_violations(root: Path, entries: set[str]) -> tuple[list[list[str]], set[str]]:
    pending, visited, bad = [(name, [name]) for name in sorted(entries)], set(), []
    while pending:
        name, chain = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        if any(name == prefix or name.startswith(prefix + ".") for prefix in FORBIDDEN):
            bad.append(chain)
            continue
        path = root.joinpath(*name.split(".")).with_suffix(".py")
        package = not path.exists()
        if package:
            path = root.joinpath(*name.split("."), "__init__.py")
        if not path.is_file():
            continue
        imports = imported_modules(path.read_text(encoding="utf-8"), name, package=package)
        # Python also executes parents' __init__.py on every submodule import.
        imports.update(".".join(name.split(".")[:i]) for i in range(1, len(name.split("."))))
        pending.extend((target, [*chain, target]) for target in sorted(imports) if target.startswith("ddagent"))
    return bad, visited


def test_all_protected_import_graphs():
    root = REPO / "src"
    files = [p for name in PROTECTED for p in (root / "ddagent" / name).rglob("*.py")]
    files += list((root / "ddagent/pipelines").glob("g0_*.py"))
    files += [root / "ddagent/experiments" / name for name in ("plan.py", "orchestrator.py")]
    assert files and all(path.is_file() for path in files)
    entries = {".".join(path.relative_to(root).with_suffix("").parts).removesuffix(".__init__") for path in files}
    bad, visited = graph_violations(root, entries)
    assert not bad, "\n".join(" -> ".join(chain) for chain in bad)
    assert all(any(name.startswith("ddagent." + package) for name in entries) for package in PROTECTED)
    assert {"ddagent.experiments.plan", "ddagent.experiments.orchestrator"} <= entries
    assert "ddagent.prereg.verify" in visited


@pytest.mark.parametrize("source", [
    "import ddagent.eval", "import ddagent.eval.strict", "from ddagent.data import gold",
    "from .. import eval", "from ..data import gold", "from ..data.gold import load",
    "import importlib; importlib.import_module('ddagent.eval')",
    "import importlib as il; il.import_module(name='ddagent.data.gold')",
    "from importlib import import_module as load; load('..eval', 'ddagent.gateway')",
    "from importlib import import_module; import_module('..data.gold', package=__package__)",
    "__import__('ddagent.eval')",
])
def test_static_graph_detects_relative_dynamic_and_transitive_imports(tmp_path, source):
    path = tmp_path / "ddagent/gateway"
    path.mkdir(parents=True)
    (path / "entry.py").write_text("from . import hidden\n", encoding="utf-8")
    (path / "hidden.py").write_text(source, encoding="utf-8")
    bad, _ = graph_violations(tmp_path, {"ddagent.gateway.entry"})
    assert bad and any("ddagent.gateway.hidden" in chain for chain in bad)


def test_graph_checks_package_initializers(tmp_path):
    path = tmp_path / "ddagent/gateway"
    path.mkdir(parents=True)
    (path / "entry.py").write_text("VALUE = 1\n", encoding="utf-8")
    (path / "__init__.py").write_text("from ..data import gold\n", encoding="utf-8")
    bad, _ = graph_violations(tmp_path, {"ddagent.gateway.entry"})
    assert bad


def test_running_gateway_has_no_gold_in_fresh_process(gateway_case):
    config = gateway_case.config.paths_config.parent / "gateway.yaml"
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
           **{key: secrets.token_urlsafe(48) for key in ("DDA_AGENT_TOKEN", "DDA_ADMIN_TOKEN", "DDA_SIGNING_SECRET")}}
    # No mutation of sys.modules: this interpreter has not imported pytest or
    # another test's legitimately offline eval/data.gold modules.
    result = subprocess.run([sys.executable, "-B", str(REPO / "tests/helpers/gateway_synthetic.py"),
                             "lifecycle", str(config)], cwd=REPO, env=env,
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"mode": "lifecycle", "stopped": True, "isolated_imports": True}
