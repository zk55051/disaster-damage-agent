"""Extract DORA declarations using AST only; never import or execute their code."""

import ast
import subprocess
from pathlib import Path
from typing import Any

from ddagent.hashing import canonical_json, sha256_text
from ddagent.schemas.tool_contracts import DoraToolsSchema, StaticParam, StaticTool

SERVERS = ("analysis", "calculate", "perception", "vis", "model", "poi")


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef, source: str) -> dict[str, StaticParam]:
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    specs = [(arg, default, "positional_only" if i < len(args.posonlyargs) else "positional_or_keyword")
             for i, (arg, default) in enumerate(zip(positional, defaults, strict=True))]
    if args.vararg:
        specs.append((args.vararg, None, "var_positional"))
    specs.extend((arg, default, "keyword_only")
                 for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True))
    if args.kwarg:
        specs.append((args.kwarg, None, "var_keyword"))
    result = {}
    for arg, default_node, kind in specs:
        value: Any = None
        default_source = "missing"
        if default_node is not None:
            try:
                value = ast.literal_eval(default_node)
                default_source = "literal"
            except (ValueError, TypeError):
                value = ast.get_source_segment(source, default_node) or ast.unparse(default_node)
                default_source = "source"
        result[arg.arg] = StaticParam(
            annotation=ast.unparse(arg.annotation) if arg.annotation is not None else None,
            default=value, default_source=default_source,
            required=default_node is None and kind not in ("var_positional", "var_keyword"),
            parameter_kind=kind,
        )
    return result


def _add(tools: dict[str, StaticTool], name: str, tool: StaticTool) -> None:
    if name in tools:
        raise ValueError(f"duplicate tool: {name}: {tools[name].source}, {tool.source}")
    for other_name, other in tools.items():
        if tool.alias == other.alias:
            raise ValueError(f"alias collision: {other_name} and {name} -> {tool.alias}")
    tools[name] = tool


def extract_module(
    path: str | Path, *, server: str | None = None, source_path: str | None = None,
) -> dict[str, StaticTool]:
    """Read decorated sync/async functions, retaining annotations and literal metadata."""
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=path.as_posix())
    tools: dict[str, StaticTool] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for decorator in node.decorator_list:
            if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == "tool" and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id == "mcp"):
                continue
            metadata = {kw.arg: kw.value for kw in decorator.keywords}
            strings = {}
            for key in ("name", "description"):
                value = metadata.get(key)
                if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
                    raise ValueError(f"{path}:{decorator.lineno}: {key} must be a literal string")
                strings[key] = value.value
            if not strings["name"]:
                raise ValueError(f"{path}:{decorator.lineno}: empty tool name")
            params = _parameters(node, source)
            payload = {"param_order": list(params),
                       "params": {name: p.model_dump(mode="json") for name, p in params.items()}}
            start = min(d.lineno for d in node.decorator_list)
            tool = StaticTool(
                alias=strings["name"].replace(".", "_"), server=server or path.stem,
                function=node.name, params=params, param_order=list(params),
                description=strings["description"],
                source=f"{source_path or path.as_posix()}#L{start}-L{node.end_lineno}",
                signature_sha256=sha256_text(canonical_json(payload)),
            )
            _add(tools, strings["name"], tool)
    return dict(sorted(tools.items()))


def extract_dora(
    dora_root: str | Path, *, expected_count: int = 108, dora_commit: str | None = None,
) -> DoraToolsSchema:
    """Extract the six fixed servers; fail count/alias checks before any export."""
    root = Path(dora_root)
    tools: dict[str, StaticTool] = {}
    counts = {}
    for server in SERVERS:
        module = extract_module(root / f"dora/tools/{server}.py", server=server,
                                source_path=f"dora/tools/{server}.py")
        counts[server] = len(module)
        for name, tool in module.items():
            _add(tools, name, tool)
    if len(tools) != expected_count:
        summary = ", ".join(f"{server}={count}" for server, count in counts.items())
        raise ValueError(f"expected {expected_count} tools, found {len(tools)} ({summary})")
    if dora_commit is None:
        result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                capture_output=True, text=True, check=False)
        if result.returncode:
            raise ValueError(f"cannot read DORA commit: {result.stderr.strip()}")
        dora_commit = result.stdout.strip()
    return DoraToolsSchema(dora_commit=dora_commit, tools=dict(sorted(tools.items())))
