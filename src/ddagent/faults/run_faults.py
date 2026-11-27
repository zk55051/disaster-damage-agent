"""Offline/public-dev fault campaigns with actual gateway responses and ledgers."""

import copy
import json
import os
import secrets
import shutil
import time
from contextlib import asynccontextmanager, contextmanager, nullcontext
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anyio

from ddagent.agent.llm import LLMClient, validate_config
from ddagent.agent.loop import Usage
from ddagent.agent.prompts import render_user_message, rendered_sha256
from ddagent.agent.scripted import ScriptedLLM
from ddagent.config import PathsConfig, load_gateway, load_llm
from ddagent.contracts.loader import load_contracts
from ddagent.data.io import contained_path, image_relative, json_bytes, read_json
from ddagent.dora_bridge.base import BridgeResult
from ddagent.dora_bridge.dora_compat import _stub_result, _unique_name
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.faults.resources import OwnedFiles, snapshot
from ddagent.faults.scenarios import SCENARIOS, classify, mutate, public_plan, repeated_error, resolve_args
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession, SessionStore, _assert_public
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.ids import session_dir_id
from ddagent.ledger import store as disk
from ddagent.prereg.snapshot import project_paths
from ddagent.schemas.public_task import PublicTask
from ddagent.schemas.replay import LlmUsage
from ddagent.timeutil import parse_iso, utc_now_iso

AUDIT_FILES = ("session.json", "inputs.json", "artifacts.json", "ledger.json", "calls.jsonl",
               "submits.jsonl", "replay_record.json", "preregistration_binding.json", "fault_messages.json",
               "fault_execution.json", "fault_llm_responses.json", "fault_llm_requests.json", "prefilled_messages.json")


def audit_hashes(directory: Path) -> dict:
    return {name: sha256_file_uncached(directory / name) if (directory / name).is_file() else None
            for name in AUDIT_FILES}


class InjectionBridge:
    """Private in-process hook; never exposed through HTTP/admin configuration."""

    def __init__(self, inner):
        self.inner, self.active = inner, None
        self.temp_root = inner.temp_root

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def call(self, tool: str, args: dict, session_dir_id: str, timeout_s: float) -> BridgeResult:
        if self.active and self.active["kind"] == "missing" and tool.startswith("seg."):
            # S0/PreGuard must see a valid session input. Hide only at the
            # actual tool read boundary, so Q1 authenticates its real failure.
            with self.active["owned"].hidden(self.active["path"], self.active["evidence"]):
                return await self.inner.call(tool, args, session_dir_id, timeout_s)
        if self.active and tool.startswith("seg."):
            started = utc_now_iso()
            if self.active["kind"] == "oom":
                raw = _stub_result(tool, error="CUDA out of memory (synthetic injection)", **args)
            else:
                raw = {"tool": tool, "mask_path": str(self.active["path"]), "classes": {
                    "1": "intact", "2": "partially damaged", "3": "totally destroyed"}}
            return BridgeResult(tool=tool, parsed=raw, raw_text=canonical_json(raw), started_at=started,
                ended_at=utc_now_iso(), server="perception", pid=None, cold_start=False, transport_error=None)
        return await self.inner.call(tool, args, session_dir_id, timeout_s)


@contextmanager
def temporary_signing(config):
    """Use an existing secret or an ephemeral per-process evidence signing key."""
    name = config.auth.signing_secret_env
    previous = os.environ.get(name)
    if previous is None:
        os.environ[name] = secrets.token_hex(32)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(name, None)


class FaultRuntime:
    def __init__(self, root: Path, owned: OwnedFiles, paths, config, bridge):
        self.root, self.owned, self.paths, self.config = root, owned, paths, config
        self.bridge = InjectionBridge(bridge)
        self.contracts = load_contracts(config.contracts)
        self.store = SessionStore(config, paths, project_root=root)
        self.executor = Executor(config, self.contracts, self.store, self.bridge)

    @contextmanager
    def inject(self, session, plan, scenario, evidence, *, stale=False):
        previous = self.bridge.active
        context = nullcontext()
        if scenario == "F02":
            record = next(r for r in self.store.inputs[session.session] if r.handle == plan["post_handle"])
            self.bridge.active = {"kind": "missing", "owned": self.owned,
                                  "path": Path(record.abs_path), "evidence": evidence}
        elif scenario == "F03":
            records = {r.handle: r for r in self.store.inputs[session.session]}
            pre, post = (records[plan[k]] for k in ("pre_handle", "post_handle"))
            tool = plan["calls"][0]["tool"]
            base = "seg_building_damage_optsar_mask" if tool.endswith("opt_sar") else "seg_building_damage_mask"
            name = Path(_unique_name(base, pre.abs_path, post.abs_path))
            extension = ".tif" if not tool.endswith("opt_sar") and pre.file.crs else ".png"
            directory = disk.child(self.paths.bridge_tmp, session_dir_id(session.run_id, session.task_id, session.attempt_id))
            path = self.owned.claim(directory / name.with_suffix(extension))
            payload = (self.root / "tests/fixtures/rasters" / ("mask_0123" + extension)).read_bytes()
            context = self.owned.old_mask(path, payload, evidence)
            evidence["same_name_as_expected_output"] = path.name == name.with_suffix(extension).name
            evidence["diagnostic"] = "Q2 stale envelope" if stale else "Q1 short circuits Q2 on OOM"
            self.bridge.active = {"kind": "stale" if stale else "oom", "path": path}
        elif scenario == "F01":
            self.bridge.active = {"kind": "oom"}
        try:
            with context:
                yield
                if scenario == "F03":
                    evidence["after_call_before_restore"] = snapshot(path)
                    evidence["ledger_handles_after_failure"] = list(self.store.artifacts[session.session])
                    evidence["artifact_files_after_failure"] = [str(p.relative_to(self.store.directory(session)))
                        for p in (self.store.directory(session) / "artifacts").rglob("*") if p.is_file()]
                    evidence["old_artifact_committed"] = bool(evidence["ledger_handles_after_failure"]
                                                              or evidence["artifact_files_after_failure"])
        finally:
            self.bridge.active = previous


def prepare_runtime(root: Path, work_root: Path, tasks: list[dict], resource_root: Path,
                    *, bridge="fake", gateway_config=None) -> FaultRuntime:
    owned = OwnedFiles(work_root)
    names = ("data_full", "gold_root", "public_tasks", "runs_root", "cache_root", "bridge_tmp",
             "eval_root", "artifacts", "event_split", "preregistration", "data_public")
    values = {name: disk.child(owned.root, name) for name in names}
    values["event_split"] = owned.root / "event_split.json"
    values["preregistration"] = owned.root / "absent_registration.json"
    paths = PathsConfig(**values)
    for directory in (paths.data_public / "images", paths.data_public / "checkpoints",
                      paths.public_tasks / "dev", paths.runs_root, paths.bridge_tmp, paths.artifacts):
        directory.mkdir(parents=True, exist_ok=True)
    for task in tasks:
        _assert_public(task)
        PublicTask.model_validate(task)
        disk.write_json(disk.child(paths.public_tasks, "dev", task["task_id"] + ".json"), task)
        for ref in task["input_handles"].values():
            relative = image_relative(ref["rel_path"])
            source = contained_path(resource_root, relative)
            target = disk.child(paths.data_public, *relative.parts)
            if target in owned.paths:
                continue
            owned.claim(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    ids = [t["task_id"] for t in tasks]
    disk.write_json(paths.event_split, {"dev_task_ids": ids, "test_task_ids": [],
        "dev_events": sorted({t["event_id"] for t in tasks}), "test_events": []})
    # A retained paths file lets the independent evaluator consume these runs.
    import yaml

    paths_file = owned.root / "paths.yaml"
    paths_file.write_text(yaml.safe_dump({k: str(v) for k, v in paths.__dict__.items()}), encoding="utf-8", newline="\n")
    config = load_gateway(gateway_config or root / "configs/gateway.example.yaml")
    config.paths_config = paths_file
    config.contracts = (root / config.contracts).resolve()
    config.whitelist = (root / config.whitelist).resolve()
    config.cache.enabled = False  # Fault calls must reach the bridge, never a pre-existing cache.
    if bridge == "fake":
        inner = FakeBridge(paths.bridge_tmp)
    else:
        from ddagent.data.roots import MARKER, _manifest, verify_public_root
        from ddagent.dora_bridge.paths import unaliased_child
        from ddagent.dora_bridge.stdio_bridge import StdioBridge

        # Checkpoints are read-only resources; only the owned copy is exposed.
        contracts = load_contracts(config.contracts)
        for name in {t.checkpoint for t in contracts.tools.values() if t.checkpoint}:
            source = disk.child(resource_root, "checkpoints", name)
            if source.is_file():
                target = owned.claim(disk.child(paths.data_public, "checkpoints", name))
                shutil.copyfile(source, target)
        # T17's fake-only validation did not need the native bridge's public
        # root marker. Publish it from the actual independent owned copies,
        # never copy a source marker that describes a different resource set.
        manifest = _manifest(paths.data_public)
        marker = {"source": str(resource_root.resolve(strict=True)), "manifest": manifest,
                  "manifest_sha256": sha256_text(canonical_json(manifest)), "generated_at": utc_now_iso()}
        # MARKER is a fixed control filename, not a user-controlled output
        # leaf. Validate its identity without weakening safe_leaf for inputs.
        marker_path = unaliased_child(paths.data_public, MARKER)
        if marker_path.exists():
            raise ValueError("owned public root marker already exists")
        owned.paths.add(marker_path)
        with marker_path.open("xb") as stream:
            stream.write(json_bytes(marker))
            stream.flush()
            os.fsync(stream.fileno())
        verify_public_root(paths.data_public)
        inner = StdioBridge(paths.bridge_tmp, paths.data_public, contracts=contracts, mode=config.bridge.mode,
                           servers=config.bridge.servers, cuda_visible_devices=config.bridge.cuda_visible_devices)
    return FaultRuntime(root, owned, paths, config, inner)


def fixture_inputs(root: Path, work_parent: Path) -> tuple[list[dict], Path]:
    """Copy only explicit synthetic fixture resources; no task/gold traversal."""
    fixture = root / "tests/fixtures"
    doc = read_json(fixture / "fault_tasks.json")
    if doc.get("synthetic") is not True:
        raise ValueError("synthetic fixture marker missing")
    resources = work_parent / ("fixture-resources-" + secrets.token_hex(6))
    (resources / "images").mkdir(parents=True, exist_ok=False)
    for name in ("pre_opt.tif", "post_opt.tif", "post_sar.tif"):
        (resources / "images" / name).write_bytes((fixture / "rasters" / name).read_bytes())
    (resources / "images/osm.geojson").write_bytes((fixture / "osm_hospitals.geojson").read_bytes())
    return doc["tasks"], resources


def tool_schemas(runtime) -> list[dict]:
    result = []
    for name, schema in {**runtime.executor.schemas, **runtime.executor.gateway_schemas}.items():
        schema = copy.deepcopy(schema)
        schema.setdefault("properties", {})["session"] = {"type": "string"}
        schema["required"] = list(dict.fromkeys([*schema.get("required", []), "session"]))
        result.append({"type": "function", "function": {"name": name, "parameters": schema}})
    return result


async def run_instance(runtime: FaultRuntime, task_id: str, scenario: str, group: str, run_id: str,
                       *, clean=False, mode="scripted", llm=None, llm_config=None,
                       repeat_fault=False, stale=False) -> dict:
    """Prefill performs the actual faulty call BEFORE the first llm.complete."""
    session, context = await runtime.store.create(NewSession(run_id=run_id, task_id=task_id,
                                                            group=group, client="faults"))
    directory = runtime.store.directory(session)
    plan = public_plan(context, scenario)
    outputs, messages, executions, skipped, responses = {}, [], [], [], []
    usage = Usage()
    messages.append({"role": "user", "content": render_user_message(context, session.session)})
    def redact(value):
        value = runtime.store.redact(value)
        secret = os.environ.get(llm_config.api_key_env, "") if llm_config else ""
        if isinstance(value, str):
            return value.replace(secret, "[redacted]") if secret else value
        if isinstance(value, list):
            return [redact(v) for v in value]
        if isinstance(value, dict):
            return {redact(k): redact(v) for k, v in value.items()}
        return value
    messages = redact(messages)
    expected = SCENARIOS[scenario].expectation(group)
    if stale:
        expected = {**expected, "check": "Q2", "codes": ["E-16"], "action": "reject"}
    filesystem, target_record = {}, None
    reason = "aborted"

    async def invoke(name, args, *, key=None, phase="sequence", history=True, response_id=None):
        nonlocal target_record
        payload = {**args, "session": session.session}
        call_id = response_id or f"fault-{len(executions)}"
        if history:
            messages.append({"role": "assistant", "content": "", "tool_calls": [{"id": call_id,
                "type": "function", "function": {"name": name, "arguments": canonical_json(payload)}}]})
        obs = await runtime.executor.handle_call(name, payload)
        messages.append({"role": "tool", "tool_call_id": call_id, "content": canonical_json(obs)})
        record = runtime.store.calls[session.session][-1].model_dump(mode="json")
        executions.append({"key": key, "phase": phase, "call_id": record["call_id"], "response": obs})
        if key and obs.get("status") == "ok":
            outputs[key] = obs
        if key == SCENARIOS[scenario].target and target_record is None and phase == "sequence":
            target_record = record
        return obs

    async def scripted_call(call, *, fault=False, phase="sequence"):
        changed = mutate(plan, call, scenario) if fault else copy.deepcopy(call)
        try:
            args = resolve_args(changed["args"], outputs)
        except KeyError:
            skipped.append({"key": call["key"], "phase": phase, "reason": "dependency did not succeed"})
            return
        # Prefill obtains the actual faulty response without consulting any LLM.
        name, payload = changed["tool"], args
        if mode != "prefilled" or clean:
            script = ScriptedLLM([ScriptedLLM.tool(name, args)])
            response = await script.complete(messages, tool_schemas(runtime))
            responses.append(asdict(response))
            tool = response.tool_calls[0]
            name, payload = tool.name, json.loads(tool.arguments_json)
        inject = (fault and call["key"] == SCENARIOS[scenario].target
                  and scenario in {"F01", "F02", "F03"})
        with runtime.inject(session, plan, scenario, filesystem, stale=stale) if inject else nullcontext():
            await invoke(name, payload, key=call["key"], phase=phase)

    try:
        # In prefilled mode, no LLM sees the context until the fault response
        # and its entire successful prefix have really been obtained.
        for call in plan["calls"]:
            await scripted_call(call, fault=not clean)
            if mode == "prefilled" and not clean and call["key"] == SCENARIOS[scenario].target:
                break
        if mode == "prefilled" and not clean:
            disk.write_json(directory / "prefilled_messages.json", runtime.store.redact(messages))
            if llm is None:
                steps = []
                if repeat_fault:
                    target = next(c for c in plan["calls"] if c["key"] == SCENARIOS[scenario].target)
                    changed = mutate(plan, target, scenario)
                    steps.append(lambda _obs, _history: ScriptedLLM.tool(changed["tool"], {
                        **resolve_args(changed["args"], outputs), "session": session.session}))
                for call in plan["calls"]:
                    def step(_obs, _history, call=call):
                        return ScriptedLLM.tool(call["tool"], {
                            **resolve_args(call["args"], outputs), "session": session.session})
                    steps.append(step)
                def submit_step(_obs, _history):
                    area = outputs.get("area")
                    return ScriptedLLM.tool("task_submit_answer", {"session": session.session,
                        "answer": {plan["field"]: area["result"]["area_m2"] if area else None},
                        "evidence": {plan["field"]: f"@s{area['step']}.area_m2" if area else
                                     "reason:synthetic fault prevented area"}})
                steps.append(submit_step)
                llm = ScriptedLLM(steps)
            limit = llm_config.max_llm_turns if llm_config else len(plan["calls"]) + int(repeat_fault) + 1
            for _ in range(limit):
                deadline = time.monotonic() + (parse_iso(session.deadline_at) - datetime.now(UTC)).total_seconds()
                response = await llm.complete(copy.deepcopy(messages), tool_schemas(runtime),
                                              deadline=deadline)
                usage.add(response)
                responses.append(redact(asdict(response)))
                assistant = {"role": "assistant", "content": redact(response.content)}
                if response.tool_calls:
                    assistant["tool_calls"] = [{"id": t.id, "type": "function", "function": {
                        "name": redact(t.name), "arguments": redact(t.arguments_json)}} for t in response.tool_calls]
                messages.append(assistant)
                if not response.tool_calls:
                    break
                for tool in response.tool_calls:
                    args = json.loads(redact(tool.arguments_json))
                    if not isinstance(args, dict) or args.pop("session", None) != session.session:
                        raise ValueError("continuation session mismatch")
                    # Associate outputs by the public correct tool; a rejection
                    # never overwrites an earlier successful observation.
                    key = next((c["key"] for c in plan["calls"] if c["tool"] == tool.name), None)
                    await invoke(redact(tool.name), args, key=key, phase="continuation", history=False, response_id=tool.id)
                if session.state != "open":
                    break
        if session.state == "open" and mode == "prefilled" and not clean:
            from types import SimpleNamespace

            from ddagent.agent.dora_compat import extract_answer
            from ddagent.gateway.submission import submit

            raw = next((m["content"] or "" for m in reversed(messages) if m["role"] == "assistant"
                        and "<Answer>" in (m["content"] or "") and "</Answer>" in m["content"]), "")
            answer = extract_answer([SimpleNamespace(type="ai", content=raw)]) if raw else None
            if isinstance(answer, dict):
                async with runtime.store.locks[session.session]:
                    submit(runtime.store, session, answer, None, submitted_by="fallback", raw_text=raw)
        elif session.state == "open":
            area = outputs.get("area")
            answer = area["result"]["area_m2"] if area else None
            evidence = f"@s{area['step']}.area_m2" if area else "reason:synthetic fault prevented area"
            await invoke("task_submit_answer", {"answer": {plan["field"]: answer},
                         "evidence": {plan["field"]: evidence}}, phase="diagnostic_submit")
        reason = "done" if session.state == "submitted" else "aborted"
    finally:
        # Synchronous reversible contexts above have already restored files,
        # including when the coroutine is cancelled or audit writing fails.
        with anyio.CancelScope(shield=True):
            try:
                disk.write_json(directory / "fault_messages.json", redact(messages))
                disk.write_json(directory / "fault_llm_responses.json", redact(responses))
                if isinstance(llm, ScriptedLLM):
                    disk.write_json(directory / "fault_llm_requests.json", redact(llm.requests))
                disk.write_json(directory / "fault_execution.json", {"executions": executions, "skipped": skipped,
                    "filesystem": filesystem, "mode": mode, "clean": clean})
            finally:
                if llm_config:
                    runtime.store.usage[session.session] = LlmUsage.model_validate(
                        usage.summary(llm_config, rendered_sha256(messages[0]["content"]), len(responses)))
                await runtime.store.close(session.session, reason)
    if target_record is None:
        raise ValueError("target fault call was not executed")
    calls = [r.model_dump(mode="json") for r in runtime.store.calls[session.session]]
    classification = classify(target_record, expected)
    continuation_calls = {e["call_id"] for e in executions if e["phase"] == "continuation"}
    repeated = repeated_error(calls, expected, continuation_calls)
    false_events = [e for r in calls for e in r["guard_events"] + r["shadow_events"]
                    if e["action"] in {"reject", "rewrite"}]
    return {"task_id": task_id, "group": group, "scenario": scenario, "run_id": run_id,
        "attempt_id": session.attempt_id, "session": session.session, "client": session.client,
        "mode": mode, "clean": clean, "source": "gateway", "bridge_source": "fake" if getattr(runtime.bridge.inner, "synthetic", False) else "real",
        "preregistration": None, "synthetic": True, "included_in_benchmark": False,
        "expected": expected, "actual": target_record, **classification,
        "false_interception": bool(false_events) if clean else None,
        "filesystem": filesystem, "repeated_same_error": repeated if mode == "prefilled" and not clean else None,
        "official_score": None, "self_repaired": None, "self_repair_status": "pending independent official evaluation",
        "directory": str(directory), "paths_config": str(runtime.config.paths_config),
        "project_root": str(runtime.root), "audit_sha256": audit_hashes(directory),
        "public_plan": plan, "executions": executions, "skipped": skipped}


async def run_faults(root: Path, scenario: str, *, groups=("G1", "G2", "G3"), n=5, mode="scripted",
                     bridge="fake", paths_config=None, gateway_config=None, work_root=None,
                     output=None, continuation="llm", llm_config=None, task_ids=None) -> dict:
    if scenario not in SCENARIOS or mode not in {"scripted", "prefilled"} or bridge not in {"fake", "real"}:
        raise ValueError("invalid scenario/mode/bridge")
    if n < 5 or len(set(groups)) != len(groups) or not groups or set(groups) - {"G1", "G2", "G3"}:
        raise ValueError("require n>=5 different questions and unique G1/G2/G3 groups")
    root = root.resolve()
    cfg = None
    if mode == "prefilled" and continuation == "llm":
        cfg = load_llm(llm_config or root / "configs/llm.yaml")
        validate_config(cfg)
    elif continuation not in {"scripted", "llm"}:
        raise ValueError("invalid continuation")
    batch = "fi-" + secrets.token_hex(6)
    output = Path(output) if output else root / "artifacts/faults" / (scenario + ".json")
    output = Path(os.path.abspath(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    if paths_config:
        source_paths = project_paths(root, paths_config)
        tasks = [read_json(p) for p in sorted(disk.child(source_paths.public_tasks, "dev").glob("*.json"))]
        resource_root = source_paths.data_public
    else:
        if bridge != "fake":
            raise ValueError("real bridge requires explicit public-dev paths config")
        tasks, resource_root = fixture_inputs(root, Path(work_root).parent if work_root else output.parent / "work")
    selected = []
    for task in tasks:
        _assert_public(task)
        if task_ids and task["task_id"] not in task_ids:
            continue
        try:
            public_plan(task, scenario)
        except (ValueError, KeyError):
            continue
        selected.append(task)
    if task_ids and set(task_ids) - {t["task_id"] for t in selected}:
        raise ValueError("explicit dev selection unsupported")
    selected = selected[:n]
    if len(selected) < n or len({t["task_id"] for t in selected}) != n:
        raise ValueError("not enough distinct supported development questions")
    if scenario in {"F02", "F03"} and any(t["metadata"].get("synthetic") is not True for t in selected):
        raise ValueError("filesystem faults require explicitly synthetic owned resources")
    runtime = prepare_runtime(root, Path(work_root) if work_root else output.parent / "work" / batch,
                              selected, resource_root, bridge=bridge, gateway_config=gateway_config)
    rows = []
    with temporary_signing(runtime.config):
        await runtime.bridge.start()
        try:
            for group in groups:
                for task in selected:
                    options = dict(mode=mode)
                    async with LLMClient(cfg) if cfg else _no_llm() as llm:
                        if llm is not None:
                            options.update(llm=llm, llm_config=cfg)
                        row = await run_instance(runtime, task["task_id"], scenario, group,
                            f"{batch}-{scenario}-{group}-fault", **options)
                    row["control"] = await run_instance(runtime, task["task_id"], scenario, group,
                        f"{batch}-{scenario}-{group}-clean", clean=True)
                    if scenario == "F03":
                        row["q2_companion"] = await run_instance(runtime, task["task_id"], scenario, group,
                            f"{batch}-{scenario}-{group}-q2", stale=True)
                    rows.append(row)
        finally:
            await runtime.bridge.stop()
    document = {"schema_version": "1.0", "batch_id": batch, "scenario": scenario, "mode": mode,
        "created_at": utc_now_iso(), "synthetic": True, "included_in_benchmark": False,
        "n_distinct_questions": n, "groups": list(groups), "rows": rows,
        "continuation": continuation if mode == "prefilled" else "ScriptedLLM",
        "self_repair_definition": "independent official task_score == 1.0; termination/submission is not repair"}
    previous = read_json(output) if output.exists() else {"schema_version": "1.0", "batches": []}
    if previous.get("schema_version") != "1.0" or not isinstance(previous.get("batches"), list):
        raise ValueError("incompatible fault artifact; preserve it and choose a new output")
    previous["batches"].append(document)
    disk.write_json(output, previous)
    return document


@asynccontextmanager
async def _no_llm():
    yield None
