"""Public-only, resumable orchestration. Evaluation runs in separate processes."""

import json
import os
import subprocess
import sys
from functools import partial
from pathlib import Path

import anyio
import httpx

from ddagent.config import ExpPlanConfig, load_gateway, load_llm
from ddagent.contracts.loader import load_contracts
from ddagent.data.io import read_json
from ddagent.experiments.plan import RunUnit, prepare
from ddagent.gateway.cache import PerceptionCache
from ddagent.hashing import sha256_file_uncached
from ddagent.ledger import store as disk
from ddagent.prereg.snapshot import code_snapshot, project_paths
from ddagent.schemas.replay import RunIndexLine
from ddagent.schemas.session import Session
from ddagent.timeutil import utc_now_iso


def isolation_identity(root: Path) -> dict:
    return {"code": code_snapshot(root), "test_sha256": sha256_file_uncached(root / "tests/integration/test_isolation.py")}


def certify_isolation(root: Path, output: Path) -> dict:
    """Explicit offline test receipt, bound to current source and test bytes."""
    before = isolation_identity(root)
    command = [sys.executable, "-B", "-m", "pytest", "tests/integration/test_isolation.py", "-q"]
    result = subprocess.run(command, cwd=root, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                            capture_output=True, timeout=900)
    if result.returncode or before != isolation_identity(root):
        raise ValueError("isolation tests failed or source changed")
    receipt = {"passed": True, "command": command[2:], "identity": before, "at": utc_now_iso()}
    output.parent.mkdir(parents=True, exist_ok=True)
    disk.write_json(output, receipt)
    return receipt


def warm_gate(root: Path, manifest: dict, paths, gateway, summary_file: Path | None = None) -> dict:
    path = summary_file or paths.artifacts / f"rgold_{manifest['exp_id']}-RGOLD_summary.json"
    summary = read_json(path)
    expected = {"split": manifest["split"], "task_ids_sha256": manifest["task_ids_sha256"],
                "event_split_sha256": manifest["event_split_sha256"],
                "public_manifest_sha256": {qid: item["sha256"] for qid, item in manifest["public"].items()}}
    contracts_path = gateway.contracts if gateway.contracts.is_absolute() else root / gateway.contracts
    contracts = load_contracts(contracts_path)
    cache = PerceptionCache(paths, contracts, dora_root=root / "third_party/DORA")
    if (any(summary.get("identity", {}).get(k) != v for k, v in expected.items()) or
            summary.get("n_tasks") != len(manifest["task_ids"]) or
            summary.get("run_id") != f"{manifest['exp_id']}-RGOLD" or
            summary.get("contracts_sha256") != sha256_file_uncached(contracts_path) or
            summary.get("dora_commit") != contracts.dora_commit or not cache.verify_warm_summary(summary)):
        raise ValueError("missing, stale or incomplete R-gold warm cache")
    return {"path": str(path), "sha256": sha256_file_uncached(path), "run_id": summary["run_id"]}


async def gates(root, manifest, paths, gateway, *, warm_summary=None, isolation_evidence=None, health_client=None):
    plan = ExpPlanConfig.model_validate(manifest["plan"])
    async def health(client):
        response = await client.get(plan.gateway_url.rstrip("/") + "/healthz")
        if response.status_code != 200 or response.json().get("ok") is not True:
            raise ValueError("gateway is not healthy")
        alive = response.json().get("bridge", {}).get("servers_alive")
        if alive is False or (isinstance(alive, dict) and (not alive or any(value is not True for value in alive.values()))):
            raise ValueError("gateway bridge is not healthy")
    if health_client is None:
        async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
            await health(client)
    else:
        await health(health_client)
    warm = None
    if plan.require_cache_warm or plan.concurrency.sessions > 1:
        if not gateway.cache.enabled:
            raise ValueError("warm-cache condition requires enabled shared cache")
        warm = await anyio.to_thread.run_sync(partial(warm_gate, root, manifest, paths, gateway, warm_summary))
    if plan.concurrency.sessions > 1:
        proof = read_json(Path(isolation_evidence)) if isolation_evidence else {}
        if (proof.get("passed") is not True or proof.get("identity") != isolation_identity(root) or
                proof.get("command") != ["-m", "pytest", "tests/integration/test_isolation.py", "-q"]):
            raise ValueError("concurrent sessions require current passing isolation receipt")
    return {"health": True, "warm_cache": warm, "concurrency": plan.concurrency.sessions}


def attempts(paths, unit: RunUnit, binding: dict | None) -> list[Session]:
    directory = disk.child(paths.runs_root, unit.run_id, unit.task_id)
    rows = []
    if directory.exists():
        for path in sorted(directory.iterdir()):
            if not path.is_dir() or path.name not in {"a1", "a2"}:
                raise ValueError("unexpected attempt; inspect recovery evidence")
            state = Session.model_validate(read_json(disk.child(path, "session.json")))
            if (state.run_id, state.task_id, state.attempt_id, state.group) != (unit.run_id, unit.task_id, path.name, unit.group):
                raise ValueError("attempt identity mismatch")
            selected = disk.child(path, "preregistration_binding.json")
            if (read_json(selected) if selected.exists() else None) != binding:
                raise ValueError("run ID already bound to another registration")
            rows.append(state)
    return rows


def closed_index(paths, unit: RunUnit, state: Session) -> bool:
    path = disk.child(paths.runs_root, unit.run_id, "index.jsonl")
    entries = [RunIndexLine.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    relevant = [e for e in entries if (e.run_id, e.task_id, e.attempt_id) == (unit.run_id, unit.task_id, state.attempt_id)]
    if len(relevant) > 1:
        raise ValueError("duplicate run index attempt")
    return state.state == "closed" and bool(relevant) and relevant[0].state == "closed"


async def orchestrate(root: Path, plan_file: str | Path, *, paths_config="configs/paths.yaml",
                      gateway_config="configs/gateway.yaml", llm_config="configs/llm.yaml",
                      preregistration=None, dry_run=False, resume=False, only_groups=None,
                      warm_summary=None, isolation_evidence=None, execute_unit=None, admin=None,
                      health_client=None) -> dict:
    root = root.resolve()
    manifest = await anyio.to_thread.run_sync(partial(prepare, root, plan_file,
        paths_config=paths_config, preregistration=preregistration))
    plan = ExpPlanConfig.model_validate(manifest["plan"])
    selected = plan.groups if only_groups is None else list(only_groups)
    if not selected or len(selected) != len(set(selected)) or set(selected) - set(plan.groups):
        raise ValueError("only_groups must be a unique subset of plan groups")
    paths = project_paths(root, paths_config)
    gateway_path = Path(gateway_config)
    gateway = load_gateway(gateway_path if gateway_path.is_absolute() else root / gateway_path)
    checked = await gates(root, manifest, paths, gateway, warm_summary=warm_summary,
                          isolation_evidence=isolation_evidence, health_client=health_client)
    paths.artifacts.mkdir(parents=True, exist_ok=True)
    saved = disk.child(paths.artifacts, f"exp_plan_{plan.exp_id}.json")
    if saved.exists() and read_json(saved) != manifest:
        raise ValueError("experiment ID already bound to different plan/registration")
    disk.write_json(saved, manifest)
    expanded = {**manifest, "selected_groups": selected, "gates": checked, "dry_run": dry_run}
    disk.write_json(paths.artifacts / "exp_plan_expanded.json", expanded)
    if dry_run:
        return expanded
    if execute_unit is None:
        from ddagent.agent.llm import LLMClient
        from ddagent.agent.loop import RunnerConfig, run_one
        from ddagent.agent.mcp_client import AdminClient, GatewayMCP
        from ddagent.pipelines.g0_fixed import run_g0_one

        llm_path = Path(llm_config)
        llm_cfg = load_llm(llm_path if llm_path.is_absolute() else root / llm_path)
        async def execute_unit(unit, binding):
            options = RunnerConfig(llm_cfg, paths.runs_root, template_dir=root / "prompts/runtime",
                preregistration=binding, secret_envs=(gateway.auth.agent_token_env,
                    gateway.auth.admin_token_env, gateway.auth.signing_secret_env))
            async with AdminClient(plan.gateway_url, os.environ[gateway.auth.admin_token_env]) as local_admin:
                async with LLMClient(llm_cfg) as llm:
                    async with GatewayMCP(plan.gateway_url.rstrip("/") + "/mcp", os.environ[gateway.auth.agent_token_env]) as gw:
                        if unit.group == "G0":
                            return await run_g0_one(unit.task_id, unit.run_id, plan.split, llm, gw, local_admin, options)
                        return await run_one(unit.task_id, unit.group, unit.run_id, plan.split, llm, gw, local_admin, options)
    if admin is None:
        from ddagent.agent.mcp_client import AdminClient

        async with AdminClient(plan.gateway_url, os.environ[gateway.auth.admin_token_env]) as owned:
            return await _execute(root, manifest, paths, selected, resume, execute_unit, owned)
    return await _execute(root, manifest, paths, selected, resume, execute_unit, admin)


async def _execute(root, manifest, paths, selected, resume, execute_unit, admin):
    plan = ExpPlanConfig.model_validate(manifest["plan"])
    log_dir = root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = disk.child(log_dir, f"exp-{plan.exp_id}.log")
    journal = paths.artifacts / "infra_reruns.jsonl"
    journal_lock = anyio.Lock()
    outcomes = []
    limiter = anyio.Semaphore(plan.concurrency.sessions)

    async def event(unit, action, **details):
        async with journal_lock:
            disk.append_jsonl(log, {"at": utc_now_iso(), **unit.__dict__, "action": action, **details})

    async def one(unit):
        async with limiter:
            previous = attempts(paths, unit, manifest["preregistration"])
            if previous and not resume:
                raise ValueError("existing attempt requires resume")
            latest = previous[-1] if previous else None
            if latest is not None:
                if closed_index(paths, unit, latest):
                    await event(unit, "skip_closed")
                    outcomes.append({**unit.__dict__, "action": "skip_closed", "state": "closed", "attempt_id": latest.attempt_id})
                    return
                # Finalize a submitted result; only interrupted open work is infra.
                await admin.close(latest.session, reason="done" if latest.state in {"submitted", "closed"} else
                                  "infra_aborted" if latest.state == "open" else
                                  "deadline" if latest.state == "expired" else latest.state)
                latest = attempts(paths, unit, manifest["preregistration"])[-1]
                if latest.state == "closed":
                    await event(unit, "finalized_submission")
                    outcomes.append({**unit.__dict__, "action": "finalized_submission", "state": "closed", "attempt_id": latest.attempt_id})
                    return
            while True:
                if latest is not None:
                    if latest.state != "infra_aborted" or latest.attempt_id != "a1" or not plan.infra_retry.max_reruns:
                        await event(unit, "retained_failure", state=latest.state)
                        outcomes.append({**unit.__dict__, "action": "retained_failure", "state": latest.state, "attempt_id": latest.attempt_id})
                        return
                    async with journal_lock:
                        rows = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []
                        if not any((r["run_id"], r["task_id"]) == (unit.run_id, unit.task_id) for r in rows):
                            disk.append_jsonl(journal, {"at": utc_now_iso(), "exp_id": plan.exp_id,
                                "run_id": unit.run_id, "task_id": unit.task_id, "group": unit.group,
                                "from_attempt": "a1", "to_attempt": "a2", "reason": "infra_aborted",
                                "preregistration": manifest["preregistration"]})
                await event(unit, "start", expected_attempt="a2" if latest else "a1")
                try:
                    await execute_unit(unit, manifest["preregistration"])
                except Exception:
                    # Retain original records and terminate any scope created before a crash.
                    states = attempts(paths, unit, manifest["preregistration"])
                    if not states or (latest and states[-1].attempt_id == latest.attempt_id):
                        await event(unit, "infrastructure_before_session")
                        raise RuntimeError("infrastructure failure before session; resume after repair") from None
                    await admin.close(states[-1].session, reason="infra_aborted")
                states = attempts(paths, unit, manifest["preregistration"])
                if not states or states[-1].attempt_id != ("a2" if latest else "a1"):
                    raise ValueError("runner did not create the expected attempt")
                latest = states[-1]
                await event(unit, "finished", state=latest.state, attempt_id=latest.attempt_id)
                if latest.state != "infra_aborted":
                    if latest.state in {"open", "submitted"}:
                        raise ValueError("runner returned an unfinished session")
                    outcomes.append({**unit.__dict__, "action": "executed", "state": latest.state, "attempt_id": latest.attempt_id})
                    return
    async with anyio.create_task_group() as group:
        for row in manifest["units"]:
            unit = RunUnit(**row)
            if unit.group in selected:
                group.start_soon(one, unit)
    result = {"exp_id": plan.exp_id, "preregistration": manifest["preregistration"],
              "outcomes": sorted(outcomes, key=lambda r: r["order_idx"])}
    disk.write_json(paths.artifacts / f"exp_{plan.exp_id}_execution.json", result)
    return result
