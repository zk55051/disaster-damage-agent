"""`python -m ddagent <group> <cmd>` 统一入口（argparse）。"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from ddagent import __version__
from ddagent.hashing import canonical_json

# All 31 leaf commands from 07 §2; implementations remain in their own tasks.
COMMAND_TASKS: dict[str, str] = {
    "case create": "N08",
    "case analyze": "N08",
    "case authorize-upload": "N08",
    "case authorize-review": "N09",
    "case authorize-workbench": "N18",
    "case confidence": "N17",
    "schemas export": "T01",
    "contracts export": "T02",
    "data inventory": "T03",
    "data split": "T03",
    "data public": "T03",
    "data build-public-root": "T03",
    "data extract-scalars": "N06",
    "prereg freeze": "T03",
    "prereg verify": "T03",
    "eval np001": "T04",
    "eval product-review": "N10",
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
    "mcp lint-schemas": "N03",
    "mcp probe-runtime": "N04",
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
    if command == "eval product-review":
        options.update({"--captures": {"required": True}, "--out": {"required": True},
                        "--rules": {"choices": ["v1", "v2"], "default": "v1"},
                        "--sources": {"default": "docs/platform_eval/n10_sources.json"}})
    if command == "case create":
        options.update({key: {"required": True} for key in ("--pre", "--post", "--name")})
        options["--gsd"] = {"type": float, "help": "米/像元。有地理参考的 GeoTIFF 可自动读取，显式填写可覆盖。"}
        options["--footprints"] = {"type": Path, "help": "可选的外业建筑轮廓，WGS84 GeoJSON，每个面代表一栋。"}
        options.update({"--modality": {"choices": ["optical"], "default": "optical"},
                        "--source": {"default": "用户上传"}, "--dev-xbd": {"action": "store_true"},
                        "--pre-date": {"help": "灾前影像日期 YYYY-MM-DD"},
                        "--post-date": {"help": "灾后影像日期 YYYY-MM-DD"},
                        "--registry": {"help": "独立案例登记目录（默认读取 DDA_CASE_ROOT）"},
                        "--weights-root": {"help": "已校验的公开资源根（默认读取 DDA_CASE_WEIGHTS_ROOT）"}})
    if command == "case confidence":
        options.update({"--case-id": {"required": True}, "--registry": {},
                        "--dora-root": {"default": "third_party/DORA"},
                        "--mask": {"help": "用于逐像元核对的本案 DORA 原始掩膜"}})
    if command == "case analyze":
        options.update({key: {"required": True} for key in ("--case-id", "--question", "--gateway-url", "--llm-config")})
        options["--open-report"] = {"action": "store_true"}
    if command in {"case authorize-upload", "case authorize-review", "case authorize-workbench"}:
        options.update({"--gateway-url": {"required": True}, "--pair": {"required": True},
                        "--admin-token-env": {"default": "DDA_ADMIN_TOKEN"}})
    if command == "schemas export":
        parser.add_argument("dir")
    if command == "contracts export":
        options["--whitelist"] = {"help": "正式工具白名单 JSON 路径"}
        options["--overrides"] = {"help": "显式语义契约 YAML；v2 须配合独立输出目录"}
        options["--out-dir"] = {"help": "独立契约输出目录，不覆盖旧契约"}
    if command == "data inventory":
        options["--dora-tool-limit"] = {"type": int, "choices": range(1, 63), "metavar": "N", "default": 11,
                                        "help": "规划白名单 DORA 工具数，1–62；默认保留旧 11 名额"}
        options["--planning-tools"] = {"help": "显式规划工具 JSON（仅 tools 列表），不开放运行时工具"}
        options["--whitelist-out"] = {"help": "独立规划白名单输出；显式工具或大于11的limit必须指定"}
        options["--header-scope"] = {"choices": ("all", "qualifying"), "default": "all",
                                     "help": "影像头读取范围；默认全部行，qualifying仅合格题"}
    if command == "data extract-scalars":
        options["--split"] = {"choices": ("dev", "test"), "required": True}
        options["--out"] = {"required": True, "help": "独立常量来源sidecar；只输出统计摘要，不回显题目"}
    if command in ("data inventory", "data split"):
        options["--event-count-deviation"] = {"help": "显式事件数偏差确认 JSON；绑定来源、映射及未定非合格样本"}
    if command == "data public" or command.startswith("run "):
        options["--split"] = {"choices": ("dev", "test")}
    if command == "prereg freeze":
        options["--stage"] = {"type": int, "choices": (1, 2), "required": True}
        options.update({"--new-version": {}, "--parent-preregistration": {}, "--reason": {},
                        "--supersedes-runs": {"nargs": "+"}})
    if command in ("prereg verify", "run local", "run g0", "run rgold", "run rref", "admin new-session",
                   "exp run", "eval convert", "eval official", "eval strict"):
        options["--preregistration"] = {}
    if command.startswith(("data ", "prereg ")):
        options["--paths-config"] = {"default": "configs/paths.yaml"}
    if command == "eval selftest":
        options.update({"--task-ids": {"nargs": "+", "required": True},
                        "--paths-config": {"default": "configs/paths.yaml"}})
    if command == "data public":
        options["--split"]["default"] = "dev"
    if command == "data split":
        options["--split-seed"] = {"type": int, "default": 20261123}
        options["--sample-seed"] = {"type": int, "default": 20261124}
    if command in ("smoke perception", "agentarts probe-message"):
        options["--task-id"] = {}
    if command == "smoke perception":
        options["--task-id"] = {"required": True}
        options["--runs"] = {"type": int, "default": 5}
        options["--mode"] = {"choices": ("persistent", "per_call")}
        options["--out"] = {}
        options["--paths-config"] = {"default": "configs/paths.yaml"}
        options["--gateway-config"] = {"default": "configs/gateway.yaml"}
        options["--gpu-index"] = {"type": int, "default": 0, "help": "NVML physical device index"}
    if command == "dora patch-status":
        options["--dora-root"] = {"default": "third_party/DORA"}
    if command == "gateway serve":
        options["--config"] = {"default": "configs/gateway.yaml"}
        options["--bridge"] = {"choices": ("stdio", "fake"), "default": "stdio"}
    if command == "gateway check-public":
        options.update({"--url": {"required": True}, "--config": {"default": "configs/gateway.yaml"},
                        "--out": {"default": "artifacts/check_public.json"}, "--timeout": {"type": float, "default": 30}})
        options["--admin-status"] = {"type": int, "choices": (403, 404), "default": 404,
                                     "help": "公网 admin 预期状态：命名隧道 404；旧 Caddy 403"}
    if command == "mcp lint-schemas":
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument("--local", action="store_true", help="通过本地 SDK tools/list 检查，无需启动模型")
        source.add_argument("--url", help="HTTPS MCP 地址；鉴权从配置指定的 agent token 环境变量读取")
        options.update({"--config": {"default": "configs/gateway.yaml"},
                        "--out": {"default": "prep/N03/schema_lint.json"},
                        "--timeout": {"type": float, "default": 30}})
    if command == "mcp probe-runtime":
        options.update({"--url": {"required": True, "help": "公网 https://<public_base_url>/mcp 或本机 http://127.0.0.1:<port>/mcp"},
                        "--config": {"default": "configs/gateway.yaml"},
                        "--out": {"default": "prep/N04/probe_runtime.json"},
                        "--pool": {"type": int, "default": 1, "help": "客户端连接池上限；1 模拟最严格的平台客户端"},
                        "--get-wait-s": {"type": float, "default": 10, "dest": "get_wait", "help": "GET 响应头等待秒数"},
                        "--timeout": {"type": float, "default": 15, "help": "tools/list 等待秒数（含连接池等待）"},
                        "--max-total": {"type": float, "default": 10, "help": "通过所需的总耗时上限（秒）"}})
    if command == "admin new-session":
        for option in ("--run-id", "--task-id", "--group"):
            options[option] = {}
    if command in ("admin close", "prompt render"):
        options["--session"] = {}
    if command.startswith("run "):
        options.update({"--run-id": {}, "--limit": {"type": int}, "--task-ids": {"nargs": "+"}})
    if command in ("run local", "run g0"):
        if command == "run local":
            options["--group"] = {"choices": ("G1", "G2", "G3"), "required": True}
            options["--concurrency"] = {"type": int, "choices": range(1, 5), "default": 1}
        options["--split"].update(required=True)
        options["--run-id"] = {"required": True}
        options["--llm-config"] = {"default": "configs/llm.yaml"}
    if command in ("run local", "run g0", "admin new-session", "admin close", "prompt render"):
        options["--gateway-url"] = {"default": "http://127.0.0.1:8080"}
        options["--gateway-config"] = {"default": "configs/gateway.yaml"}
        options["--paths-config"] = {"default": "configs/paths.yaml"}
    if command == "admin new-session":
        for option in ("--group", "--task-id", "--run-id"):
            options[option]["required"] = True
        options["--group"]["choices"] = ("G1", "G2", "G3")
        options["--split"] = {"choices": ("dev", "test"), "required": True}
    if command in ("admin close", "prompt render"):
        options["--session"]["required"] = True
    if command == "admin close":
        options["--reason"] = {"choices": ("done", "deadline", "infra_aborted", "aborted"), "required": True}
    if command == "run rgold":
        options["--split"].update(required=True)
        options["--run-id"] = {"required": True}
        options["--paths-config"] = {"default": "configs/paths.yaml"}
        options["--gateway-config"] = {"default": "configs/gateway.yaml"}
        for option in ("--warm-cache", "--diagnose-placeholders"):
            options[option] = {"action": "store_true"}
    if command in ("eval convert", "eval official", "eval strict", "runs pack"):
        options["--run-id"] = {}
    if command in ("eval convert", "eval official", "eval strict"):
        options["--run-id"]["required"] = True
        options["--paths-config"] = {"default": "configs/paths.yaml"}
    if command == "eval convert":
        options["--split"] = {"choices": ("dev", "test"), "required": True}
        options["--source"] = {"choices": ("auto", "gateway", "rgold", "rref"), "default": "auto"}
        options["--rref-dir"] = {}
    if command in ("eval official", "eval strict"):
        options["--variant"] = {"choices": ("raw", "resolved"), "default": "resolved"}
    if command == "eval strict":
        options["--rgold-run-id"] = {"help": "Attach ordered taxonomy using already evaluated R-gold reference"}
        options["--contracts"] = {"help": "Explicit versioned contracts; must match closed-run environment receipts"}
    if command in ("exp run", "run agentarts"):
        options["--plan"] = {}
    if command == "exp run":
        options.update({"--dry-run": {"action": "store_true"}, "--resume": {"action": "store_true"}})
        options["--plan"]["required"] = True
        options.update({"--only-groups": {}, "--warm-summary": {}, "--isolation-evidence": {}})
    if command in ("exp run", "exp report", "run rref"):
        options["--paths-config"] = {"default": "configs/paths.yaml"}
    if command in ("exp run", "run rref"):
        options["--llm-config"] = {"default": "configs/llm.yaml"}
    if command == "exp run":
        options["--gateway-config"] = {"default": "configs/gateway.yaml"}
    if command == "run rref":
        options["--exp"] = {"default": "exp1126"}
        options["--resume"] = {"action": "store_true"}
        options["--split"]["required"] = True
    if command == "exp report":
        options["--exp"] = {"required": True}
    if command == "faults run":
        options.update({"--design": {"choices": ("t17", "public_dev_v2"), "default": "t17"},
                        "--scenario": {"required": True, "choices": tuple(f"F{i:02d}" for i in range(1, 11))},
                        "--groups": {"default": "G1,G2,G3"},
                        "--mode": {"choices": ("scripted", "prefilled"), "default": "scripted"},
                        "--n": {"type": int, "default": 5},
                        "--bridge": {"choices": ("fake", "real"), "default": "fake"},
                        "--continuation": {"choices": ("scripted", "llm"), "default": "llm"},
                        "--paths-config": {}, "--gateway-config": {}, "--work-root": {}, "--out": {},
                        "--llm-config": {"default": "configs/llm.yaml"}, "--task-ids": {"nargs": "+"}})
    if command == "runs pack":
        options["--run-id"]["required"] = True
        options.update({"--out": {"required": True}, "--paths-config": {"default": "configs/paths.yaml"},
                        "--include-rasters": {"action": "store_true"}})
    for option, kwargs in options.items():
        if option == "--group" and command in ("run local", "admin new-session"):
            kwargs["dest"] = "group_option"
        parser.add_argument(option, **kwargs)


def main(argv: Sequence[str] | None = None) -> int:
    # Windows redirected streams otherwise inherit a legacy locale encoding.
    # Keep CLI output UTF-8 for JSON consumers and Chinese help text alike.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.group == "eval" and args.command == "product-review":
        from pathlib import Path

        from ddagent.eval.product_review import review_files

        try:
            review_files(Path(args.sources), Path(args.captures), Path(args.out), args.rules)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            print(f"product-review: invalid or unavailable evidence ({type(exc).__name__})", file=sys.stderr)
            return 1
        return 0
    if args.group == "case":
        if args.command == "analyze":
            from ddagent.product.conversation import cli_analyze

            return cli_analyze(args)
        import os
        from pathlib import Path

        if args.command in {"authorize-upload", "authorize-review", "authorize-workbench"}:
            from ddagent.product.upload import authorize_browser

            try:
                approved = authorize_browser(args.gateway_url, args.pair, os.environ.get(args.admin_token_env, ""),
                                             review=args.command == "authorize-review", workbench=args.command == "authorize-workbench")
            except ValueError:
                approved = False
            print("本机浏览器配对成功" if approved else "本机浏览器配对失败")
            return 0 if approved else 1
        from ddagent.product.cases import CaseRegistry

        registry = args.registry or os.environ.get("DDA_CASE_ROOT")
        if args.command == "confidence":
            from ddagent.product.confidence import compute_case_confidence

            if not registry:
                print("请指定 --registry 或 DDA_CASE_ROOT。", file=sys.stderr)
                return 1
            try:
                case = CaseRegistry(Path(registry)).open(args.case_id)
                compute_case_confidence(case, dora_root=Path(args.dora_root),
                                        mask_path=Path(args.mask) if args.mask else None)
            except (OSError, ValueError, RuntimeError) as exc:
                print(f"可信度补算失败：{exc}", file=sys.stderr)
                return 1
            print(canonical_json({"case_id": case.case_id, "confidence_cached": True}))
            return 0
        weights = args.weights_root or os.environ.get("DDA_CASE_WEIGHTS_ROOT")
        if not registry or not weights:
            print("请指定 --registry 与 --weights-root，或在本机配置对应的环境变量。", file=sys.stderr)
            return 1
        try:
            case = CaseRegistry(Path(registry), Path(weights)).create(
                Path(args.pre), Path(args.post), gsd=args.gsd, name=args.name, modality=args.modality,
                source=args.source, demo_xbd=args.dev_xbd, pre_date=args.pre_date, post_date=args.post_date,
                footprints=args.footprints)
        except (OSError, ValueError, KeyError) as exc:
            print(str(exc) if isinstance(exc, ValueError) else "案例登记失败，请检查输入和资源权限。", file=sys.stderr)
            return 1
        print(canonical_json({"case_id": case.case_id, "manifest_sha256": case.manifest_sha256}))
        return 0
    if args.group == "mcp":
        return _mcp_probe(args) if args.command == "probe-runtime" else _mcp_lint(args)
    if getattr(args, "task", None) == "N06":
        return _extract_scalars(args)
    if getattr(args, "task", None) == "T03":
        return _t03(args)
    if getattr(args, "task", None) == "T04":
        return _t04(args)
    if getattr(args, "task", None) == "T06":
        return _t06(args)
    if getattr(args, "task", None) == "T07":
        return _t07(args)
    if getattr(args, "task", None) == "T12":
        return _t12(args)
    if getattr(args, "task", None) == "T13":
        return _t12(args) if args.command == "g0" else _t13(args)
    if getattr(args, "task", None) == "T14":
        return _t14(args)
    if getattr(args, "task", None) == "T15":
        return _t15(args)
    if getattr(args, "task", None) == "T17":
        return _t17(args)
    if getattr(args, "task", None) == "T18":
        return _t18(args)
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
            schema, contracts = export_contracts(Path.cwd(), whitelist_path=args.whitelist,
                                                overrides_path=args.overrides, output_dir=args.out_dir)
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


def _t18(args: argparse.Namespace) -> int:
    import os
    from functools import partial
    from pathlib import Path

    import anyio

    from ddagent.config import load_gateway
    from ddagent.contracts.loader import load_contracts
    from ddagent.contracts.merge import load_whitelist
    from ddagent.gateway.schema_profiles import exposed_names
    from ddagent.ops.check_public import check_public
    from ddagent.ops.runpack import pack_run
    from ddagent.prereg.snapshot import project_paths

    try:
        root = Path.cwd()
        if args.group == "runs":
            paths = project_paths(root, args.paths_config)
            manifest = pack_run(paths.runs_root, args.run_id, Path(args.out), include_rasters=args.include_rasters)
            print(canonical_json({"run_id": args.run_id, "files": len(manifest["files"]),
                                  "excluded": len(manifest["excluded"]), "out": str(Path(args.out).absolute())}))
            return 0
        config = load_gateway(args.config)
        contracts = load_contracts(root / config.contracts)
        whitelist_path = root / config.whitelist
        if whitelist_path.exists():
            whitelist = load_whitelist(whitelist_path)
            if set(whitelist.tools) != set(contracts.tools) or contracts.whitelist != whitelist:
                raise ValueError("whitelist differs from contracts")
        elif contracts.whitelist_source == "formal":
            raise ValueError("formal whitelist unavailable")
        token = os.environ.get(config.auth.agent_token_env, "")
        from ddagent.gateway.logging import configure_logging
        configure_logging(root / config.logging.dir, config.logging.level,
                          secret_envs=(config.auth.agent_token_env, config.auth.admin_token_env,
                                       config.auth.signing_secret_env))
        result = anyio.run(partial(check_public, args.url, expected_url=config.server.public_base_url,
            agent_token=token, expected_tools=sorted(exposed_names(config, contracts)),
            output=Path(args.out).resolve(), timeout_s=args.timeout, admin_status=args.admin_status,
            get_stream=config.mcp.transport.get_stream))
        print(canonical_json(result))
        return 0 if result["ok"] else 1
    except Exception:
        print("deployment command failed: check configuration, safe paths and retained diagnostics", file=sys.stderr)
        return 1


def _mcp_lint(args: argparse.Namespace) -> int:
    from functools import partial
    from pathlib import Path

    import anyio

    from ddagent.config import load_gateway
    from ddagent.contracts.loader import load_contracts
    from ddagent.ops.schema_lint import lint_schemas

    try:
        config = load_gateway(args.config)
        contracts = load_contracts(Path.cwd() / config.contracts)
        report = anyio.run(partial(lint_schemas, config=config, contracts=contracts, output=Path(args.out).resolve(),
                                  url=args.url, timeout_s=args.timeout))
        print(canonical_json(report))
        return 0
    except Exception:
        print("schema lint failed: check configuration, HTTPS endpoint and agent credentials", file=sys.stderr)
        return 1


def _mcp_probe(args: argparse.Namespace) -> int:
    import os
    from functools import partial
    from pathlib import Path

    import anyio

    from ddagent.config import load_gateway
    from ddagent.contracts.loader import load_contracts
    from ddagent.gateway.schema_profiles import exposed_names
    from ddagent.ops.probe_runtime import probe_runtime

    try:
        config = load_gateway(args.config)
        contracts = load_contracts(Path.cwd() / config.contracts)
        report = anyio.run(partial(
            probe_runtime, args.url, public_base_url=config.server.public_base_url,
            token=os.environ.get(config.auth.agent_token_env, ""),
            expected_tools=sorted(exposed_names(config, contracts)), output=Path(args.out).resolve(),
            pool=args.pool, get_wait_s=args.get_wait, list_timeout_s=args.timeout, max_total_s=args.max_total))
        print(canonical_json(report))
        return 0 if report["ok"] else 1
    except Exception:
        print("runtime probe failed: check URL, configuration and agent credentials", file=sys.stderr)
        return 1


def _t17(args: argparse.Namespace) -> int:
    from functools import partial
    from pathlib import Path

    import anyio

    from ddagent.faults.run_faults import run_faults

    try:
        if args.design == "public_dev_v2":
            from ddagent.faults.public_dev_campaign import run_public_dev_faults

            run_faults = run_public_dev_faults
        result = anyio.run(partial(run_faults, Path.cwd(), args.scenario, groups=args.groups.split(","),
            n=args.n, mode=args.mode, bridge=args.bridge, paths_config=args.paths_config,
            gateway_config=args.gateway_config, work_root=args.work_root, output=args.out,
            continuation=args.continuation, llm_config=args.llm_config, task_ids=args.task_ids))
        print(canonical_json({"batch_id": result["batch_id"], "scenario": result["scenario"],
            "n_distinct_questions": result["n_distinct_questions"], "rows": len(result["rows"]), "synthetic": True}))
        return 0 if all(r["expected_behavior_observed"] and not r["control"]["false_interception"]
                        and r.get("q2_companion", {"expected_behavior_observed": True})["expected_behavior_observed"]
                        for r in result["rows"]) else 1
    except Exception:
        print("fault campaign failed: check public dev selection, owned resources and retained audit", file=sys.stderr)
        return 1


def _t12(args: argparse.Namespace) -> int:
    import os
    from pathlib import Path

    import anyio

    from ddagent.agent.llm import LLMClient, validate_config
    from ddagent.agent.loop import RunnerConfig, run_one
    from ddagent.agent.mcp_client import AdminClient, GatewayMCP
    from ddagent.agent.prompts import render_user_message
    from ddagent.config import load_gateway, load_llm
    from ddagent.ids import validate_run_id
    from ddagent.ledger import store as disk
    from ddagent.prereg.snapshot import project_paths
    from ddagent.schemas.public_task import PublicTask
    from ddagent.schemas.session import Session

    try:
        root = Path.cwd()
        # Verify before loading test manifests, starting clients, or consulting
        # credentials. The gateway repeats this same gate at session creation.
        if getattr(args, "split", None) == "test":
            from ddagent.prereg.verify import verify
            if not verify(root, paths_config=args.paths_config, preregistration=args.preregistration)["ok"]:
                print("test run refused: prereg verify failed", file=sys.stderr)
                return 1
        if args.group == "run" and getattr(args, "concurrency", 1) != 1:
            print("concurrency >1 refused: requires verified isolation, R-gold warm-cache "
                  "and an experiment plan (05 §3; T13/T15)", file=sys.stderr)
            return 1
        gateway = load_gateway(args.gateway_config)
        paths = project_paths(root, args.paths_config)
        admin_token = os.environ.get(gateway.auth.admin_token_env)
        if not admin_token:
            raise ValueError("missing admin credential")
        async def execute():
            async with AdminClient(args.gateway_url, admin_token) as admin:
                if args.group == "admin":
                    if args.command == "new-session":
                        result = await admin.new_session(run_id=args.run_id, task_id=args.task_id,
                            group=args.group_option, split=args.split, preregistration=args.preregistration)
                        print(canonical_json(result))
                    else:
                        result = await admin.close(args.session, args.reason)
                        # This administrative command may return a local path;
                        # runner output never uses it as a write destination.
                        print(canonical_json(result))
                    return 0
                if args.group == "prompt":
                    state = await admin.confirmed_session(args.session)
                    directory = disk.child(paths.runs_root, state.run_id, state.task_id, state.attempt_id)
                    saved = Session.model_validate_json(disk.child(directory, "session.json").read_text(encoding="utf-8"))
                    if saved.session != state.session:
                        raise ValueError("prompt scope mismatch")
                    task = PublicTask.model_validate_json(disk.child(directory, "public_task.json").read_text(encoding="utf-8"))
                    if task.task_id != state.task_id:
                        raise ValueError("prompt task mismatch")
                    context = {key: getattr(task, key) for key in
                               ("task_id", "question", "metadata", "answer_fields", "answer_format")}
                    print(render_user_message(context, state.session, template_dir=root / "prompts/runtime"), end="")
                    return 0
                validate_run_id(args.run_id)
                if args.limit is not None and args.limit < 1:
                    raise ValueError("limit must be positive")
                directory = disk.child(paths.public_tasks, args.split)
                available = {p.stem for p in directory.glob("*.json")}
                ids = args.task_ids or sorted(available)
                if len(ids) != len(set(ids)) or set(ids) - available or not ids:
                    raise ValueError("task ids must be unique members of the public split")
                if args.limit:
                    ids = ids[:args.limit]
                cfg = load_llm(args.llm_config)
                validate_config(cfg)
                agent_token = os.environ.get(gateway.auth.agent_token_env)
                if not agent_token:
                    raise ValueError("missing agent credential")
                options = RunnerConfig(cfg, paths.runs_root, template_dir=root / "prompts/runtime",
                    secret_envs=(gateway.auth.agent_token_env, gateway.auth.admin_token_env,
                                 gateway.auth.signing_secret_env))
                if args.split == "test" or args.preregistration:
                    from ddagent.prereg.selection import identity, select

                    options.preregistration = identity(root, select(root, paths.preregistration, args.preregistration))
                async with LLMClient(cfg) as llm:
                    async with GatewayMCP(args.gateway_url.rstrip("/") + "/mcp", agent_token) as gw:
                        failed = False
                        for task_id in ids:
                            if args.command == "g0":
                                from ddagent.pipelines.g0_fixed import run_g0_one
                                result = await run_g0_one(task_id, args.run_id, args.split, llm, gw, admin, options)
                            else:
                                result = await run_one(task_id, args.group_option, args.run_id, args.split,
                                                       llm, gw, admin, options)
                            print(canonical_json({key: getattr(result, key) for key in
                                ("session", "run_id", "task_id", "attempt_id", "state", "reason", "turns")}))
                            failed |= result.reason != "done"
                return 1 if failed else 0
        return anyio.run(execute)
    except Exception:
        # No configuration value, request body, credentials or HTTP errors leak.
        print("local/admin/prompt command failed: check configuration, credentials and session scope",
              file=sys.stderr)
        return 1


def _t13(args: argparse.Namespace) -> int:
    import anyio

    from ddagent.pipelines.rgold import run_rgold

    async def execute():
        return await run_rgold(args.split, args.run_id, args.warm_cache,
            paths_config=args.paths_config, gateway_config=args.gateway_config,
            diagnose_placeholders=args.diagnose_placeholders, task_ids=args.task_ids, limit=args.limit,
            preregistration=args.preregistration)
    try:
        result = anyio.run(execute)
        # Diagnostic details live only in the evaluation artifact, not stdout.
        if args.diagnose_placeholders:
            print(canonical_json({"status": result["status"], "selected": result["selected"]}))
            return 0 if result["selected"] else 1
        print(canonical_json(result))
        return 0 if result["completed"] and (not args.warm_cache or result["warm_cache_complete"]) else 1
    except Exception:
        print("R-gold failed: check split/preregistration, dev placeholder diagnosis and replay evidence",
              file=sys.stderr)
        return 1


def _t07(args: argparse.Namespace) -> int:
    from pathlib import Path

    import uvicorn

    from ddagent.config import load_gateway
    from ddagent.contracts.loader import load_contracts
    from ddagent.contracts.merge import load_whitelist
    from ddagent.gateway.app import create_app
    from ddagent.gateway.selfcheck import selfcheck
    from ddagent.prereg.snapshot import project_paths

    try:
        root = Path.cwd()
        config = load_gateway(args.config)
        config = config.model_copy(update={
            key: (getattr(config, key) if getattr(config, key).is_absolute() else root / getattr(config, key)).resolve()
            for key in ("paths_config", "contracts", "whitelist")})
        config.logging.dir = (root / config.logging.dir).resolve()
        paths = project_paths(root, config.paths_config)
        selfcheck(config, paths)
        contracts = load_contracts(config.contracts)
        if config.whitelist.exists():
            whitelist = load_whitelist(config.whitelist)
            if set(whitelist.tools) != set(contracts.tools) or contracts.whitelist != whitelist:
                raise ValueError("whitelist does not match contracts; export contracts first")
        elif contracts.whitelist_source == "formal":
            raise ValueError("formal contracts require the matching whitelist")
        if args.bridge == "fake":
            from ddagent.dora_bridge.fake_bridge import FakeBridge

            bridge = FakeBridge(paths.bridge_tmp)
        elif config.product is not None:
            # The first registered case owns the native bridge. A real bridge
            # on the benchmark public root would scan unrelated images here.
            bridge = None
        else:
            from ddagent.dora_bridge.stdio_bridge import StdioBridge

            bridge = StdioBridge(paths.bridge_tmp, paths.data_public, contracts=contracts,
                                mode=config.bridge.mode, servers=config.bridge.servers,
                                cuda_visible_devices=config.bridge.cuda_visible_devices)
        app = create_app(config, paths, contracts, bridge)
        from ddagent.gateway.logging import configure_logging
        configure_logging(config.logging.dir, config.logging.level,
                          secret_envs=(config.auth.agent_token_env, config.auth.admin_token_env,
                                       config.auth.signing_secret_env))
        uvicorn.run(app, host=config.server.host, port=config.server.port, workers=1,
                    proxy_headers=False, access_log=True, log_config=None, log_level=config.logging.level.lower())
        return 0
    except (OSError, ValueError, RuntimeError):
        # Exception text from config validation may contain environment values.
        print("gateway startup failed: check configuration, isolation and token requirements", file=sys.stderr)
        return 1


def _t06(args: argparse.Namespace) -> int:
    from pathlib import Path

    if args.group == "dora":
        from ddagent.dora_bridge.patch_status import patch_status

        status = patch_status(args.dora_root)
        print(canonical_json({"status": status}))
        return 1 if status == "unknown" else 0
    import anyio

    from ddagent.config import load_gateway
    from ddagent.pipelines.smoke import load_case, run_smoke

    try:
        # Deny heldout/unknown IDs before loading gold or starting any services.
        load_case(Path.cwd(), args.task_id, args.paths_config)
        gateway = load_gateway(args.gateway_config)
        async def run():
            return await run_smoke(Path.cwd(), args.task_id, runs=args.runs,
                mode=args.mode or gateway.bridge.mode, out=args.out, paths_config=args.paths_config,
                gpu_index=args.gpu_index, timeout_s=gateway.bridge.step_timeout_s,
                gateway_config=args.gateway_config,
                mtime_tolerance_s=gateway.bridge.mtime_tolerance_s,
                bridge_options={"servers": gateway.bridge.servers,
                                "cuda_visible_devices": gateway.bridge.cuda_visible_devices})
        report = anyio.run(run)
        print(canonical_json({"summary": report["summary"], "gates": report["gates"],
                              "stage1_pass": report["stage1_pass"]}))
        return 0 if report["summary"]["all_ok"] else 1
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"smoke perception failed: {exc}", file=sys.stderr)
        return 1


def _t15(args: argparse.Namespace) -> int:
    from functools import partial
    from pathlib import Path

    import anyio

    try:
        if args.group == "run":
            from ddagent.experiments.rref import run_rref

            if args.run_id or args.task_ids or args.limit:
                raise ValueError("R-ref uses the complete frozen split and exp ID")
            result = run_rref(Path.cwd(), args.split, exp_id=args.exp, paths_config=args.paths_config,
                llm_config=args.llm_config, preregistration=args.preregistration, resume=args.resume)
            print(canonical_json({"run_id": result["run_id"], "status": result["status"]}))
        elif args.command == "run":
            from ddagent.experiments.orchestrator import orchestrate

            result = anyio.run(partial(orchestrate, Path.cwd(), args.plan, paths_config=args.paths_config,
                gateway_config=args.gateway_config, llm_config=args.llm_config,
                preregistration=args.preregistration, dry_run=args.dry_run, resume=args.resume,
                only_groups=args.only_groups.split(",") if args.only_groups is not None else None,
                warm_summary=Path(args.warm_summary) if args.warm_summary else None,
                isolation_evidence=args.isolation_evidence))
            print(canonical_json(result))
            if not args.dry_run and any(r["state"] != "closed" for r in result["outcomes"]):
                return 1
        else:
            from ddagent.eval.report import generate_report

            result = generate_report(Path.cwd(), args.exp, paths_config=args.paths_config)
            print(canonical_json({"exp_id": args.exp, "json": str(result[0]), "markdown": str(result[1])}))
        return 0
    except Exception:
        print("experiment command failed: check plan, preregistration, gates and retained evidence", file=sys.stderr)
        return 1


def _t14(args: argparse.Namespace) -> int:
    from pathlib import Path
    from subprocess import SubprocessError

    try:
        if args.command == "convert":
            from ddagent.eval.to_dora import convert_run

            convert_run(Path.cwd(), args.run_id, args.split, paths_config=args.paths_config,
                        source=args.source, rref_dir=args.rref_dir, preregistration=args.preregistration)
        elif args.command == "official":
            from ddagent.eval.official import official_run

            official_run(Path.cwd(), args.run_id, args.variant, paths_config=args.paths_config, preregistration=args.preregistration)
        else:
            from ddagent.eval.strict import strict_run

            strict_run(Path.cwd(), args.run_id, paths_config=args.paths_config, preregistration=args.preregistration,
                       contracts_path=args.contracts)
            if args.rgold_run_id:
                from ddagent.eval.taxonomy import add_taxonomy

                add_taxonomy(Path.cwd(), args.run_id, args.rgold_run_id, variant=args.variant,
                             paths_config=args.paths_config)
        print(canonical_json({"run_id": args.run_id, "operation": args.command, "ok": True}))
        return 0
    except (OSError, ValueError, TypeError, KeyError, SubprocessError):
        print(f"eval {args.command} failed: required input missing, inconsistent or invalid", file=sys.stderr)
        return 1


def _t04(args: argparse.Namespace) -> int:
    from pathlib import Path
    from subprocess import SubprocessError

    try:
        if args.command == "np001":
            from ddagent.eval.np001 import run_np001

            report = run_np001(Path.cwd() / "artifacts/n_p0_01_repro_log.txt")
            print(f"N-P0-01: {len(report['cases'])} official cases matched; artifacts/n_p0_01_repro_log.txt")
        else:
            from ddagent.eval.selftest import selftest

            selftest(Path.cwd(), args.task_ids, paths_config=args.paths_config)
            print("official selftest: three development questions passed all per-question metrics")
        return 0
    except (OSError, ValueError, TypeError, KeyError, SubprocessError) as exc:
        message = str(exc) if type(exc) is ValueError else "required input unavailable or invalid"
        print(f"eval {args.command} failed: {message}", file=sys.stderr)
        return 1


def _extract_scalars(args: argparse.Namespace) -> int:
    """Restricted public preparation; failures never echo manifest contents."""
    from pathlib import Path

    from ddagent.config import load_paths
    from ddagent.data.scalar_constants import (
        _plain_path,
        _read_document,
        prepare_scalar_overlay,
        write_scalar_overlay,
    )

    root = Path.cwd()
    try:
        config = Path(args.paths_config)
        paths = load_paths(config if config.is_absolute() else root / config)

        def location(path):
            return path if path.is_absolute() else root / path

        registration = _plain_path(location(paths.preregistration))
        if registration.exists() and _read_document(registration)[0].get("stage2"):
            raise ValueError("data changes refused after stage 2 freeze")
        split, split_sha = _read_document(_plain_path(location(paths.event_split)))
        document = prepare_scalar_overlay(location(paths.public_tasks), args.split, split[args.split + "_task_ids"])
        document["event_split_sha256"] = split_sha
        protected = [location(value) for value in paths.__dict__.values()]
        protected += [root / name for name in ("src", "tests", "configs", "prompts", "docs", "third_party", ".git")]
        digest = write_scalar_overlay(document, Path(args.out), protected)
        print(canonical_json({"split": args.split, **document["summary"], "sidecar_sha256": digest,
                              "extractor_version": document["extractor_version"], "grammar_sha256": document["grammar_sha256"]}))
        return 0
    except (OSError, ValueError, TypeError, KeyError):
        print("data extract-scalars failed: invalid scope, public input or new sidecar destination", file=sys.stderr)
        return 1


def _t03(args: argparse.Namespace) -> int:
    """All data operations use explicit configuration in the current project."""
    import csv
    from pathlib import Path

    from ddagent.data.io import contained_path, json_bytes, publish_files, read_json
    from ddagent.hashing import sha256_file
    from ddagent.prereg.snapshot import project_paths

    root = Path.cwd()
    try:
        # Reject direct test publication before even loading configuration/data.
        if args.group == "data" and args.command == "public" and args.split == "test":
            raise ValueError("test manifests may only be generated by prereg stage 1")
        if args.group == "prereg":
            if args.command == "verify":
                from ddagent.prereg.verify import verify

                result = verify(root, paths_config=args.paths_config, preregistration=args.preregistration)
                print(canonical_json(result))
                return 0 if result["ok"] else 1
            from ddagent.prereg.freeze import freeze

            freeze(root, stage=args.stage, paths_config=args.paths_config, new_version=args.new_version,
                   parent_preregistration=args.parent_preregistration, reason=args.reason,
                   supersedes_runs=args.supersedes_runs)
            print(f"prereg stage {args.stage} frozen; commit immediately")
            return 0
        paths = project_paths(root, args.paths_config)
        registration = read_json(paths.preregistration) if paths.preregistration.exists() else {}
        if registration.get("stage2"):
            raise ValueError("data changes refused after stage 2 freeze")
        override_file = root / "configs/event_map.overrides.json"
        overrides = read_json(override_file) if override_file.exists() else {}
        if args.command == "build-public-root":
            from ddagent.data.roots import build_public_root

            build_public_root(paths.data_full, paths.data_public)
            print("public root built and verified")
        elif args.command == "inventory":
            from ddagent.data.event_deviation import load_event_deviation
            from ddagent.data.inventory import build_inventory, draft_whitelist, write_inventory
            from ddagent.schemas.tool_contracts import DoraToolsSchema, Whitelist

            default_out = (root / "configs/tool_whitelist.json").resolve()
            whitelist_out = Path(args.whitelist_out).resolve() if args.whitelist_out else default_out
            planning_path = Path(args.planning_tools).resolve() if args.planning_tools else None
            if (planning_path is not None or args.dora_tool_limit > 11) and (
                    not args.whitelist_out or whitelist_out == default_out):
                raise ValueError("expanded planning requires an explicit independent --whitelist-out")
            protected = [paths.data_full, paths.data_public, paths.gold_root, paths.public_tasks,
                         paths.runs_root, paths.cache_root, paths.bridge_tmp, paths.eval_root,
                         root / "configs", paths.artifacts / "inventory"]
            if whitelist_out != default_out and (any(whitelist_out.is_relative_to(p.resolve()) for p in protected) or
                                                  whitelist_out == planning_path):
                raise ValueError("planning whitelist output cannot overwrite inputs, configurations or inventory")
            selected = None
            if planning_path is not None:
                planning = read_json(planning_path)
                if not isinstance(planning, dict) or set(planning) != {"tools"}:
                    raise ValueError("planning tools JSON must contain only tools")
                selected = planning["tools"]
            deviation = load_event_deviation(args.event_count_deviation) if args.event_count_deviation else None
            rows, summary = build_inventory(paths.data_full, overrides, event_count_deviation=deviation,
                                             header_scope=args.header_scope)
            write_inventory(paths.artifacts / "inventory", rows, summary)
            if not summary["event_count_matches_45"] and not summary.get("event_count_deviation", {}).get("verified"):
                raise ValueError("event count differs from 45; inspect summary and record OPEN_QUESTIONS before continuing")
            schema = DoraToolsSchema.model_validate_json((root / "configs/dora_tools_schema.json").read_text(encoding="utf-8"))
            draft = draft_whitelist(rows, known_tools=set(schema.tools), max_dora_tools=args.dora_tool_limit,
                                     selected_tools=selected)
            summary["whitelist_coverage"] = draft["coverage"]
            summary["whitelist_coverage_target_met"] = draft["coverage_target_met"]
            summary["dora_tool_limit"] = args.dora_tool_limit
            summary["whitelist_out"] = str(whitelist_out)
            summary["whitelist_selection"] = "explicit" if selected is not None else "frequency"
            summary["planning_tools_sha256"] = sha256_file(planning_path) if planning_path is not None else None
            # T02's strict Whitelist accepts these four fields only. Diagnostics
            # and the four fixed gateway tools stay out of its wire contract.
            document = Whitelist.model_validate({k: draft[k] for k in ("tools", "source", "approved_by", "generated_at")})
            content = json_bytes(document.model_dump(mode="json"))
            from ddagent.hashing import sha256_bytes

            summary["whitelist_sha256"] = sha256_bytes(content)
            write_inventory(paths.artifacts / "inventory", rows, summary)
            publish_files({whitelist_out: content})
            if not draft["coverage_target_met"]:
                raise ValueError(f"{args.dora_tool_limit}-tool whitelist cannot reach 95% complete-question coverage; review summary")
            print(f"inventory: {len(rows)} questions; draft whitelist coverage={draft['coverage']:.6f}; approval pending")
        elif args.command == "split":
            from ddagent.data.event_deviation import load_event_deviation, recorded_deviation
            from ddagent.data.inventory import build_inventory, verify_planning_whitelist
            from ddagent.data.public_manifest import prepare_manifests
            from ddagent.data.split import split_inventory

            if "stage1" in registration:
                raise ValueError("event split is immutable after stage 1")
            directory = paths.artifacts / "inventory"
            summary = read_json(directory / "summary.json")
            audit = summary.get("event_count_deviation")
            deviation = load_event_deviation(args.event_count_deviation) if args.event_count_deviation else None
            if deviation != recorded_deviation(audit):
                raise ValueError("split requires the same explicit event-count deviation as inventory")
            if (not summary["event_count_matches_45"] and audit is None) or not summary.get("whitelist_coverage_target_met"):
                raise ValueError("inventory requires 45 events and >=95% whitelist coverage before splitting")
            if sha256_file(directory / "inventory.csv") != summary["inventory_sha256"]:
                raise ValueError("inventory.csv changed since inventory generation")
            with (directory / "inventory.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            for row in rows:
                if row["qualifying"] not in ("True", "False"):
                    raise ValueError("invalid inventory qualifying flag")
                row["qualifying"] = row["qualifying"] == "True"
            sources = {p.name: sha256_file(contained_path(paths.data_full, Path("tasks") / p.name))
                       for p in contained_path(paths.data_full, "tasks").glob("*.json")}
            if sources != summary["source_tasks_sha256"]:
                raise ValueError("source tasks changed since inventory")
            rebuilt, current = build_inventory(paths.data_full, overrides, event_count_deviation=deviation,
                                                header_scope=summary.get("header_scope", "all"))
            if current.get("event_count_deviation") != audit:
                raise ValueError("inventory event-count deviation audit changed")
            if not current["event_count_matches_45"] and audit is None:
                raise ValueError("inventory requires 45 events or an explicit verified deviation before splitting")

            def identity(values):
                from ddagent.data.inventory import COLUMNS

                return sorted(tuple(str(r[k]) if r[k] is not None else "" for k in COLUMNS) for r in values)

            if identity(rows) != identity(rebuilt):
                raise ValueError("inventory rows differ from source tasks and image headers")
            planning_audit = verify_planning_whitelist(summary, rebuilt)
            split = split_inventory(rows, sources, split_seed=args.split_seed, sample_seed=args.sample_seed,
                                    event_count_deviation=audit, header_scope=current["header_scope"])
            split["planning_whitelist"] = planning_audit
            # Once development questions are exposed, a new selection cannot
            # silently move them into holdout. Validate before replacing split.
            prepare_manifests(paths.data_full, paths.public_tasks, "dev", split["dev_task_ids"], overrides)
            publish_files({paths.event_split: json_bytes(split)})
            print(f"split: {len(split['dev_events'])} dev events; {len(split['test_task_ids'])} heldout questions")
            if split["diagnostics"]["fewer_than_20"]:
                print("warning: fewer than 20 heldout questions; actual count retained")
        elif args.command == "public":
            from ddagent.data.public_manifest import prepare_manifests

            split = read_json(paths.event_split)
            documents = prepare_manifests(paths.data_full, paths.public_tasks, "dev", split["dev_task_ids"], overrides)
            publish_files(documents)
            print(f"generated {len(documents)} dev public manifests")
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        # Only our controlled operational errors are safe to show; validation
        # errors may contain question text or full secret endpoint values.
        message = str(exc) if type(exc) is ValueError else "required input unavailable or invalid"
        print(f"{args.group} {args.command} failed: {message}", file=sys.stderr)
        return 1
