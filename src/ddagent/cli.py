"""`python -m ddagent <group> <cmd>` 统一入口（argparse）。"""

import argparse
import sys
from collections.abc import Sequence

from ddagent import __version__
from ddagent.hashing import canonical_json

# All 31 leaf commands from 07 §2; implementations remain in their own tasks.
COMMAND_TASKS: dict[str, str] = {
    "schemas export": "T01",
    "contracts export": "T02",
    "data inventory": "T03",
    "data split": "T03",
    "data public": "T03",
    "data build-public-root": "T03",
    "prereg freeze": "T03",
    "prereg verify": "T03",
    "eval np001": "T04",
    "eval selftest": "T04",
    "smoke perception": "T06",
    "dora patch-status": "T06",
    "gateway serve": "T07",
    "admin new-session": "T12",
    "admin close": "T12",
    "prompt render": "T12",
    "run local": "T12",
    "run g0": "T13",
    "run rgold": "T13",
    "eval convert": "T14",
    "eval official": "T14",
    "eval strict": "T14",
    "run rref": "T15",
    "exp run": "T15",
    "exp report": "T15",
    "agentarts probe-message": "T16",
    "run agentarts": "T16",
    "faults run": "T17",
    "gateway check-public": "T18",
    "runs pack": "T18",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ddagent", description="DORA 建筑损毁核查智能体")
    parser.add_argument("--version", action="version", version=__version__)
    groups = parser.add_subparsers(dest="group", required=True)
    doctor = groups.add_parser("doctor", help="检查环境与数据根隔离")
    doctor.add_argument("--json", action="store_true", help="只输出一个 JSON 对象")
    subcommands = {}
    for command, task in COMMAND_TASKS.items():
        group, name = command.split()
        if group not in subcommands:
            group_parser = groups.add_parser(group)
            subcommands[group] = group_parser.add_subparsers(dest="command", required=True)
        leaf = subcommands[group].add_parser(name, help=f"实现任务 {task}")
        leaf.set_defaults(task=task)
        _register_arguments(leaf, command)
    return parser


def _register_arguments(parser: argparse.ArgumentParser, command: str) -> None:
    """Expose documented argument shapes without running future task logic."""
    options: dict[str, dict] = {}
    if command == "schemas export":
        parser.add_argument("dir")
    if command == "contracts export":
        options["--whitelist"] = {"help": "正式工具白名单 JSON 路径"}
    if command == "data public" or command.startswith("run "):
        options["--split"] = {"choices": ("dev", "test")}
    if command == "prereg freeze":
        options["--stage"] = {"type": int, "choices": (1, 2)}
    if command in ("smoke perception", "agentarts probe-message"):
        options["--task-id"] = {}
    if command == "smoke perception":
        options["--runs"] = {"type": int}
    if command == "gateway serve":
        options["--config"] = {}
    if command == "gateway check-public":
        options["--url"] = {}
    if command in ("admin new-session", "admin close", "prompt render"):
        for option in ("--session", "--run-id", "--task-id", "--group", "--reason"):
            options[option] = {}
    if command.startswith("run "):
        options.update({"--run-id": {}, "--limit": {"type": int}, "--task-ids": {"nargs": "+"}})
    if command == "run local":
        options["--group"] = {"choices": ("G1", "G2", "G3")}
    if command == "run rgold":
        for option in ("--warm-cache", "--diagnose-placeholders"):
            options[option] = {"action": "store_true"}
    if command in ("eval convert", "eval official", "eval strict", "runs pack"):
        options["--run-id"] = {}
    if command in ("exp run", "run agentarts"):
        options["--plan"] = {}
    if command == "exp run":
        options.update({"--dry-run": {"action": "store_true"}, "--resume": {"action": "store_true"}})
    if command == "exp report":
        options["--exp"] = {}
    if command == "faults run":
        options.update({"--scenario": {}, "--groups": {}, "--mode": {"choices": ("scripted", "prefilled")}})
    if command == "runs pack":
        options["--out"] = {}
    for option, kwargs in options.items():
        parser.add_argument(option, **kwargs)


def main(argv: Sequence[str] | None = None) -> int:
    # Windows redirected streams otherwise inherit a legacy locale encoding.
    # Keep CLI output UTF-8 for JSON consumers and Chinese help text alike.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.group == "doctor":
        from ddagent.doctor import collect_diagnostics

        report = collect_diagnostics()
        if args.json:
            print(canonical_json(report))
        else:
            import json

            print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    if args.group == "schemas" and args.command == "export":
        from ddagent.schemas import export_schemas

        try:
            paths = export_schemas(args.dir)
        except OSError as exc:
            print(f"schema export failed: {exc}", file=sys.stderr)
            return 1
        print(f"exported {len(paths)} schemas")
        return 0
    if args.group == "contracts" and args.command == "export":
        from pathlib import Path

        from ddagent.contracts.export import export_contracts

        try:
            schema, contracts = export_contracts(Path.cwd(), whitelist_path=args.whitelist)
        except (OSError, ValueError, SyntaxError, TypeError) as exc:
            print(f"contracts export failed: {exc}", file=sys.stderr)
            for note in getattr(exc, "__notes__", []):
                print(note, file=sys.stderr)
            return 1
        print(f"exported {len(schema.tools)} DORA tools")
        print(f"whitelist ({contracts.whitelist_source}): {', '.join(contracts.tools)}")
        print(f"{len(contracts.tools)} whitelist + {len(contracts.gateway_tools)} gateway tools")
        for warning in contracts.warnings:
            print(f"warning: {warning}")
        return 0
    print(f"not implemented yet ({args.task})")
    return 2
