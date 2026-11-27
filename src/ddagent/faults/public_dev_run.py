"""N07 extension of T17: minimal public prefixes and matched LLM controls.

This runner consumes public dev tasks only. It preserves the gateway protocol,
the public tool listing, the ordinary LLM budgets and whole-object fallback.
"""

import copy
import io
import json
import os
import time
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import anyio
import numpy as np
from PIL import Image

from ddagent.agent.dora_compat import extract_answer, to_model_tool_name
from ddagent.agent.llm import LLMDeadline, LLMError, LLMRetryExhausted, validate_config
from ddagent.agent.loop import Usage
from ddagent.agent.prompts import render_user_message, rendered_sha256
from ddagent.data.io import read_json
from ddagent.dora_bridge.dora_compat import _unique_name
from ddagent.faults.public_dev import (
    answer_from_outputs,
    build_public_dev_plan,
    resolve_public_dev_args,
)
from ddagent.faults.resources import snapshot
from ddagent.faults.scenarios import SCENARIOS, classify, mutate, repeated_error
from ddagent.gateway.fallback_provenance import derive_last_submit
from ddagent.gateway.schema_profiles import decode_compat, public_tools
from ddagent.gateway.sessions import NewSession
from ddagent.gateway.submission import submit
from ddagent.hashing import canonical_json, sha256_file_uncached
from ddagent.ids import session_dir_id
from ddagent.ledger import store as disk
from ddagent.schemas.replay import LlmUsage
from ddagent.timeutil import parse_iso

N07_AUDIT_FILES = (
    "session.json", "public_task.json", "inputs.json", "artifacts.json", "ledger.json",
    "calls.jsonl", "submits.jsonl", "replay_record.json", "fallback.json",
    "n07_plan.json", "n07_execution.json", "n07_messages.json", "n07_responses.json",
    "n07_prefilled_messages.json", "n07_usage.json", "n07_fallback_selection.json",
)


def model_tools(runtime) -> list[dict]:
    """Use the exact ordered listing, descriptions and schemas used by N06."""
    return [{"type": "function", "function": {
        "name": to_model_tool_name(tool.name), "description": tool.description or "",
        "parameters": tool.inputSchema}}
        for tool in public_tools(runtime.config, runtime.contracts)]


@contextmanager
def owned_injection(runtime, session, plan: dict, scenario: str, filesystem: dict, *, stale=False):
    """F03's synthetic stale mask matches the real input grid, unlike a 64px fixture."""
    if scenario != "F03":
        if scenario == "F02":
            record = next(item for item in runtime.store.inputs[session.session]
                          if item.handle == plan["post_handle"])
            runtime.owned.owned(Path(record.abs_path))
        with runtime.inject(session, plan, scenario, filesystem, stale=stale):
            yield
        return
    records = {record.handle: record for record in runtime.store.inputs[session.session]}
    pre, post = (records[plan[key]] for key in ("pre_handle", "post_handle"))
    runtime.owned.owned(Path(pre.abs_path))
    runtime.owned.owned(Path(post.abs_path))
    optical = plan["calls"][0]["tool"] == "seg_building_damage"
    base = "seg_building_damage_mask" if optical else "seg_building_damage_optsar_mask"
    extension = ".tif" if optical and pre.file.crs else ".png"
    directory = disk.child(runtime.paths.bridge_tmp,
                           session_dir_id(session.run_id, session.task_id, session.attempt_id))
    name = Path(_unique_name(base, pre.abs_path, post.abs_path)).with_suffix(extension)
    path = runtime.owned.claim(directory / name)
    import rasterio

    with rasterio.open(pre.abs_path) as source:
        array = np.zeros((source.height, source.width), dtype=np.uint8)
        if extension == ".tif":
            from rasterio.io import MemoryFile

            with MemoryFile() as memory:
                with memory.open(driver="GTiff", width=source.width, height=source.height,
                                 count=1, dtype="uint8", crs=source.crs,
                                 transform=source.transform) as target:
                    target.write(array, 1)
                payload = memory.read()
        else:
            stream = io.BytesIO()
            Image.fromarray(array).save(stream, format="PNG")
            payload = stream.getvalue()
    previous = runtime.bridge.active
    filesystem.update(same_name_as_expected_output=True,
                      payload_origin="synthetic zeros matching public input grid; not a prediction",
                      diagnostic="Q2 stale envelope" if stale else "Q1 short circuits Q2 on OOM")
    try:
        with runtime.owned.old_mask(path, payload, filesystem):
            runtime.bridge.active = {"kind": "stale" if stale else "oom", "path": path}
            yield
            filesystem["after_call_before_restore"] = snapshot(path)
            filesystem["ledger_handles_after_failure"] = list(runtime.store.artifacts[session.session])
            filesystem["artifact_files_after_failure"] = [str(p.relative_to(runtime.store.directory(session)))
                for p in (runtime.store.directory(session) / "artifacts").rglob("*") if p.is_file()]
            filesystem["old_artifact_committed"] = bool(filesystem["ledger_handles_after_failure"]
                                                         or filesystem["artifact_files_after_failure"])
    finally:
        runtime.bridge.active = previous


async def run_public_dev_instance(runtime, task_id: str, scenario: str, group: str, run_id: str,
                                  *, clean: bool = False, mode: str = "scripted", llm=None,
                                  llm_config=None, stale: bool = False) -> dict:
    """Execute one locked cell. The caller owns startup, billing and serial order."""
    if scenario not in SCENARIOS or group not in {"G1", "G2", "G3"} or mode not in {"scripted", "prefilled"}:
        raise ValueError("invalid N07 cell")
    if mode == "prefilled" and (llm is None or llm_config is None):
        raise ValueError("N07 prefilled cells require an explicit continuation and unchanged LLM configuration")
    if llm_config is not None:
        validate_config(llm_config)
    session, context = await runtime.store.create(NewSession(run_id=run_id, task_id=task_id,
                                                            group=group, client="faults"))
    directory = runtime.store.directory(session)
    outputs, executions, responses, skipped = {}, [], [], []
    usage = Usage()
    prompt = render_user_message(context, session.session)
    messages = [{"role": "user", "content": prompt}]
    reason, turns, last_submit_call_id = "done", 0, None
    target_record, plan, filesystem = None, None, {}
    expected = SCENARIOS[scenario].expectation(group)
    if stale:
        expected = {**expected, "check": "Q2", "codes": ["E-16"], "action": "reject"}
    deadline = time.monotonic() + (parse_iso(session.deadline_at) - datetime.now(UTC)).total_seconds()

    def redact(value):
        value = runtime.store.redact(value)
        secret = os.environ.get(llm_config.api_key_env, "") if llm_config else ""
        if isinstance(value, str):
            return value.replace(secret, "[redacted]") if secret else value
        if isinstance(value, list):
            return [redact(item) for item in value]
        if isinstance(value, dict):
            return {redact(key): redact(item) for key, item in value.items()}
        return value

    async def invoke(name, args, *, key=None, phase="sequence", response_id=None):
        nonlocal target_record, last_submit_call_id
        payload = {**args, "session": session.session}
        identifier = response_id or f"prefill-{len(executions)}"
        if response_id is None:
            messages.append({"role": "assistant", "content": "", "reasoning_content": "", "tool_calls": [{
                "id": identifier, "type": "function", "function": {
                    "name": name, "arguments": canonical_json(payload)}}]})
        if runtime.config.mcp.schema_profile == "compat":
            schemas = runtime.executor.schemas | runtime.executor.gateway_schemas
            payload = decode_compat(payload, schemas[name]) if name in schemas else payload
        observation = await runtime.executor.handle_call(name, payload)
        messages.append({"role": "tool", "tool_call_id": identifier, "content": canonical_json(observation)})
        record = runtime.store.calls[session.session][-1].model_dump(mode="json")
        executions.append({"key": key, "phase": phase, "call_id": record["call_id"], "response": observation})
        if key and observation.get("status") == "ok":
            outputs[key] = observation
        if key == plan["fault_target_key"] and target_record is None and phase == "sequence":
            target_record = record
        if name == "task_submit_answer" and observation.get("status") == "ok":
            last_submit_call_id = record["call_id"]
        return observation

    try:
        plan = build_public_dev_plan({**context, "split": runtime.store.task(session).split}, scenario,
                                     tool_aliases={tool["function"]["name"] for tool in model_tools(runtime)})
        disk.write_json(directory / "n07_plan.json", plan)
        sequence = plan["prefill_calls"] if mode == "prefilled" else plan["calls"]
        for call in sequence:
            changed = mutate(plan, call, scenario) if not clean else copy.deepcopy(call)
            try:
                if scenario == "F10" and call["key"] == plan["fault_target_key"]:
                    normal_args = resolve_public_dev_args(call["args"], outputs)
                    if (type(normal_args.get("b")) not in {int, float} or normal_args["b"] <= 0):
                        raise ValueError("F10 needs a positive actual normal denominator before injecting zero")
                args = resolve_public_dev_args(changed["args"], outputs)
            except KeyError:
                skipped.append({"key": call["key"], "reason": "dependency did not succeed"})
                continue
            is_target = call["key"] == plan["fault_target_key"]
            inject = not clean and is_target and scenario in {"F01", "F02", "F03"}
            if inject:
                with owned_injection(runtime, session, plan, scenario, filesystem, stale=stale):
                    await invoke(changed["tool"], args, key=call["key"])
            else:
                await invoke(changed["tool"], args, key=call["key"])
        if mode == "scripted":
            answer, evidence = answer_from_outputs(plan, outputs, allow_missing=not clean)
            await invoke("task_submit_answer", {"answer": answer, "evidence": evidence}, phase="diagnostic_submit")
        else:
            disk.write_json(directory / "n07_prefilled_messages.json", redact(messages))
            tools = model_tools(runtime)
            for _ in range(llm_config.max_llm_turns):
                if session.state != "open":
                    break
                remaining = deadline - time.monotonic()
                if remaining < llm_config.request_timeout_s:
                    reason = "deadline"
                    break
                turns += 1
                try:
                    with anyio.fail_after(remaining):
                        response = await llm.complete(copy.deepcopy(messages), tools, deadline=deadline)
                except LLMError as exc:
                    usage.attempts += exc.attempts
                    usage.failed_turns += 1
                    responses.append({"error": exc.code, "attempts": exc.attempts, "errors": exc.errors})
                    reason = "deadline" if isinstance(exc, LLMDeadline) else (
                        "infra_aborted" if isinstance(exc, LLMRetryExhausted) else "aborted")
                    break
                except TimeoutError:
                    usage.failed_turns += 1
                    reason = "deadline"
                    break
                usage.add(response)
                responses.append(redact(asdict(response)))
                assistant = {"role": "assistant", "content": redact(response.content)}
                if response.reasoning_content is not None:
                    assistant["reasoning_content"] = redact(response.reasoning_content)
                if response.tool_calls:
                    assistant["tool_calls"] = [{"id": call.id, "type": "function", "function": {
                        "name": redact(call.name), "arguments": redact(call.arguments_json)}} for call in response.tool_calls]
                messages.append(assistant)
                for call in response.tool_calls:
                    try:
                        args = json.loads(redact(call.arguments_json))
                    except (ValueError, TypeError):
                        args = None
                    if not isinstance(args, dict) or args.pop("session", None) != session.session:
                        messages.append({"role": "tool", "tool_call_id": call.id, "content": canonical_json({
                            "runner_error": "tool arguments must be an object with this task's session"})})
                        continue
                    await invoke(redact(call.name), args, phase="continuation", response_id=call.id)
                disk.write_json(directory / "n07_messages.json", redact(messages))
                disk.write_json(directory / "n07_responses.json", redact(responses))
                if not response.tool_calls:
                    break
            if session.state == "open" and reason != "infra_aborted":
                async with runtime.store.locks[session.session]:
                    expired = await anyio.to_thread.run_sync(runtime.store.expire, session)
                    if expired:
                        reason = "deadline"
                    elif last_submit_call_id is not None:
                        selected = derive_last_submit(session, runtime.store.calls[session.session],
                                                      runtime.store.submits[session.session], last_submit_call_id)
                        submit(runtime.store, session, selected.answer, selected.evidence,
                               submitted_by="fallback", fallback_provenance=selected.provenance)
                        disk.write_json(directory / "n07_fallback_selection.json", selected.provenance)
                    else:
                        ai = [SimpleNamespace(type="ai", content=item["content"]) for item in messages
                              if item["role"] == "assistant"]
                        answer = extract_answer(ai)
                        raw = next((item["content"] or "" for item in reversed(messages)
                                    if item["role"] == "assistant" and "<Answer>" in (item["content"] or "")
                                    and "</Answer>" in item["content"]), None)
                        if raw is None:
                            raw = next((item["content"] or "" for item in reversed(messages)
                                        if item["role"] == "assistant"), "")
                        submit(runtime.store, session, redact(answer) if isinstance(answer, dict) else {}, None,
                               submitted_by="fallback", raw_text=redact(raw))
    except BaseException:
        reason = "infra_aborted"
        raise
    finally:
        with anyio.CancelScope(shield=True):
            try:
                summary = usage.summary(llm_config, rendered_sha256(prompt), turns) if llm_config else None
                if summary is not None:
                    runtime.store.usage[session.session] = LlmUsage.model_validate(summary)
                disk.write_json(directory / "n07_messages.json", redact(messages))
                disk.write_json(directory / "n07_responses.json", redact(responses))
                disk.write_json(directory / "n07_execution.json", {"executions": executions,
                    "skipped": skipped, "filesystem": filesystem, "mode": mode, "clean": clean,
                    "design": "N07_public_dev_v2", "reason": reason})
                if summary is not None:
                    disk.write_json(directory / "n07_usage.json", {**summary, "coverage": usage.coverage()})
            except BaseException:
                reason = "infra_aborted"
                raise
            finally:
                await runtime.store.close(session.session, reason)
    if target_record is None:
        raise ValueError("N07 target call was not reached; retain this invalid preflight")
    calls = [record.model_dump(mode="json") for record in runtime.store.calls[session.session]]
    continuation = {item["call_id"] for item in executions if item["phase"] == "continuation"}
    false_events = [event for record in calls for event in record["guard_events"] + record["shadow_events"]
                    if event["action"] in {"reject", "rewrite"}]
    replay = read_json(directory / "replay_record.json")
    return {"design": "N07_public_dev_v2", "scenario": scenario, "task_id": task_id, "group": group,
        "run_id": run_id, "attempt_id": session.attempt_id, "mode": mode, "clean": clean,
        "synthetic": True, "owned_resources_only": True, "included_in_benchmark": False,
        "expected": expected, "actual": target_record, **classify(target_record, expected),
        "false_interception": bool(false_events) if clean and mode == "scripted" else None,
        "repeated_same_error": repeated_error(calls, expected, continuation) if mode == "prefilled" else None,
        "directory": str(directory), "filesystem": filesystem, "paths_config": str(runtime.config.paths_config),
        "public_plan": plan, "final": replay["final"], "state": replay["state"], "reason": reason,
        "audit_sha256": {name: sha256_file_uncached(directory / name) if (directory / name).is_file() else None
                         for name in N07_AUDIT_FILES},
        "official_score": None, "self_repaired": None}
