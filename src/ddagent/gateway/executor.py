"""T07 pipeline boundary: P1/S0, Bridge, minimal Q1/Q5 and record-before-return."""

import copy
import os
import re
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager, nullcontext
from functools import partial
from pathlib import Path
from typing import Any

import anyio

from ddagent.config import GatewayConfig
from ddagent.contracts.loader import Contracts
from ddagent.dora_bridge.base import Bridge
from ddagent.dora_bridge.normalize import normalize_tool_arguments
from ddagent.gateway.monitor import ResourceSampler
from ddagent.gateway.parameters import parameter_schema, validate_args
from ddagent.gateway.sessions import SessionStore
from ddagent.hashing import canonical_json
from ddagent.ids import call_id, looks_like_raw_path, session_dir_id
from ddagent.ledger import store as disk
from ddagent.ledger.handles import commit_outputs, discard_outputs
from ddagent.schemas.calls import CallMetrics, Observation, ToolCallRecord
from ddagent.schemas.common import Scope
from ddagent.schemas.errors import ErrorObject, GuardEvent, make_error
from ddagent.schemas.session import Session, StateTransition
from ddagent.timeutil import parse_iso, utc_now_iso


class CallFailure(Exception):
    def __init__(self, code: str, message: str, *, check: str | None = None,
                 failed: bool = False, subcode: str | None = None):
        self.error = make_error(code, message, **({"subcode": subcode} if subcode else {}))
        self.check, self.failed = check, failed


@asynccontextmanager
async def service_for_call(bridge: Bridge, tool: str) -> AsyncIterator[int | None]:
    """Map SDK initialization failures before entering the tool/output stage."""
    async with AsyncExitStack() as stack:
        try:
            pid = await stack.enter_async_context(bridge.service(tool))
        except TimeoutError:
            raise CallFailure("E-11", "tool service initialization timed out", failed=True) from None
        except Exception:
            raise CallFailure("E-10", "tool service initialization failed", failed=True) from None
        yield pid


async def pre_guard(session: Session, tool: str, args: dict) -> tuple[dict, list, list]:
    """T08: P2–P8, same function for shadow and enforce."""
    return args, [], []


async def idempotency_lookup(session: Session, tool: str, args: dict) -> None:
    """T08: lookup after pre-guard, before cache."""
    return None


async def cache_lookup(session: Session, tool: str, args: dict) -> None:
    """T08: materialize only perception cache, then run post-guard."""
    return None


async def post_guard(session: Session, tool: str, raw: dict) -> None:
    """T09: remaining Q1 and Q2–Q4, before atomic commit."""


def observation_error(alias: str, step: int, error: ErrorObject, *, failed: bool = False) -> dict:
    value = {"schema_version": "1.0", "status": "failed" if failed else "rejected", "tool": alias, "step": step,
             "error": error.model_dump(mode="json", exclude_none=True)}
    if failed:
        value["result"] = None
    Observation.model_validate(value)
    return value


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


class Executor:
    def __init__(self, config: GatewayConfig, contracts: Contracts, sessions: SessionStore, bridge: Bridge) -> None:
        self.config, self.contracts, self.sessions, self.bridge = config, contracts, sessions, bridge
        self.schemas = {tool.alias: {"type": "object", "properties": {
            name: parameter_schema(param) for name, param in tool.params.items()},
            "required": [name for name in tool.param_order if tool.params[name].required],
            "additionalProperties": False} for tool in contracts.tools.values()}
        self.gateway_schemas = {
            "meta_inspect_scene": {"type": "object", "properties": {}, "required": []},
            "ledger_list_artifacts": {"type": "object", "properties": {}, "required": []},
            "task_submit_answer": {"type": "object", "properties": {"answer": {"type": "object"},
                                   "evidence": {"type": "object"}}, "required": ["answer", "evidence"]}}
        if config.demo.enabled:
            self.gateway_schemas["task_open"] = {"type": "object", "properties": {"task_id": {"type": "string"}},
                                                  "required": ["task_id"]}
        self.secrets = [os.environ.get(name, "") for name in
                        (config.auth.agent_token_env, config.auth.admin_token_env, config.auth.signing_secret_env)]

    def public_result(self, value: Any, mapping: dict[str, str]) -> Any:
        if isinstance(value, dict):
            return {self.public_result(key, mapping): self.public_result(item, mapping)
                    for key, item in value.items() if key != "_meta"}
        if isinstance(value, list):
            return [self.public_result(item, mapping) for item in value]
        if isinstance(value, str):
            if value in mapping:
                return mapping[value]
            for secret in self.secrets:
                if secret:
                    value = value.replace(secret, "[redacted]")
            # Replace paths echoed inside free text too. Unregistered paths are
            # never promoted to handles and never exposed to the Agent.
            for path, handle in sorted(mapping.items(), key=lambda item: -len(item[0])):
                value = value.replace(path, handle)
            if value in self.contracts.tools:
                return value
            if looks_like_raw_path(value) or re.search(r"(?:[A-Za-z]:[\\/]|https?://|(?:^|\s)/)", value):
                return "[redacted path]"
        return value

    def redact_secrets(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {self.redact_secrets(key): self.redact_secrets(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.redact_secrets(item) for item in value]
        if isinstance(value, str):
            for secret in self.secrets:
                if secret:
                    value = value.replace(secret, "[redacted]")
        return value

    async def handle_call(self, alias: str, arguments: dict) -> dict:
        public_alias = self.redact_secrets(alias) if re.fullmatch(r"[A-Za-z0-9_]{1,128}", alias) else "unknown"
        session = self.sessions.get(arguments.get("session"))
        if session is None:
            return observation_error(public_alias, 0, make_error("E-05", "unknown session"))
        # Shield the transaction from MCP disconnect cancellation. Work is
        # bounded by the Bridge timeout/deadline and shutdown drains it.
        async with self.sessions.locks[session.session]:
            with anyio.CancelScope(shield=True):
                async with AsyncExitStack() as stack:
                    return await self._handle(session, alias, public_alias, arguments, stack)

    async def _handle(self, session: Session, alias: str, public_alias: str, arguments: dict,
                      stack: AsyncExitStack) -> dict:
        step, started, tick = session.next_step, utc_now_iso(), time.monotonic()
        session.next_step += 1
        tool_name = self.contracts.alias_to_dotted.get(alias, "gateway." + public_alias)
        raw_args, resolved, raw, records, events, shadow = {}, None, None, [], [], []
        executed, cold, lock_wait = False, False, 0.
        sampling = {}
        try:
            await anyio.to_thread.run_sync(self.sessions.persist, session)
            if await anyio.to_thread.run_sync(self.sessions.expire, session):
                raise CallFailure("E-11", "session is expired or not open")
            try:
                # Check the original payload too, before recursive normalization.
                if len(canonical_json(arguments).encode("utf-8")) > self.config.budgets.max_args_bytes:
                    raise ValueError("arguments too large")
                raw_args = normalize_tool_arguments({k: v for k, v in arguments.items() if k != "session"})
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise CallFailure("E-01", "invalid or oversized arguments", check="P1") from None
            schema = self.schemas.get(alias) or self.gateway_schemas.get(alias)
            if schema is None or not validate_args(raw_args, schema):
                raise CallFailure("E-01", "tool is not allowed or arguments do not match schema", check="P1")
            tool = self.contracts.tools.get(tool_name)
            sources = {r.handle: r.abs_path for r in self.sessions.inputs[session.session]}
            sources.update({handle: a.path for handle, a in self.sessions.artifacts[session.session].items()})
            path_params = self.contracts.path_params(tool_name) if tool else []
            if any(not isinstance(raw_args[name], str) or raw_args[name] not in sources for name in path_params):
                raise CallFailure("E-05", "file arguments require a handle from this session; available: "
                                  + ", ".join(sorted(sources)), check="S0")
            if any(looks_like_raw_path(value) for value in _strings(raw_args)):
                raise CallFailure("E-05", "raw paths and URLs are not allowed; use session handles", check="S0")
            resolved = copy.deepcopy(raw_args)
            for name in path_params:
                # Revalidate path identity on every call, after resolving the handle.
                path = sources[raw_args[name]]
                root = self.sessions.paths.data_public if raw_args[name].startswith("@in.") else self.sessions.directory(session)
                relative = Path(path).relative_to(root)
                checked = disk.child(root, *relative.parts)
                if not checked.is_file():
                    raise CallFailure("E-05", "handle file is unavailable", check="S0")
                resolved[name] = str(checked)
            if tool is None:
                raw = self._gateway(alias, session)
                observation = self._success(public_alias, step,
                    self.public_result(raw, {path: handle for handle, path in sources.items()}), [])
            else:
                resolved, events, shadow = await pre_guard(session, tool_name, resolved)
                await idempotency_lookup(session, tool_name, resolved)
                await cache_lookup(session, tool_name, resolved)
                waiting = time.monotonic()
                # Keep ownership in this task through _record(), including
                # durable registration and rollback. handle_call closes stack.
                await stack.enter_async_context(self.bridge.locked())
                lock_wait = time.monotonic() - waiting
                remaining = (parse_iso(session.deadline_at) - parse_iso(utc_now_iso())).total_seconds()
                if remaining <= 0:
                    await anyio.to_thread.run_sync(self.sessions.expire, session)
                    raise CallFailure("E-11", "session deadline exceeded")
                async with service_for_call(self.bridge, tool_name) as pid:
                    remaining = (parse_iso(session.deadline_at) - parse_iso(utc_now_iso())).total_seconds()
                    if remaining <= 0:
                        await anyio.to_thread.run_sync(self.sessions.expire, session)
                        raise CallFailure("E-11", "session deadline exceeded")
                    with (ResourceSampler(0, pid, interval_s=self.config.monitor.sample_ms / 1000)
                          if tool.gpu else nullcontext()) as sampler:
                        executed = True
                        result = await self.bridge.call(tool_name, resolved,
                            session_dir_id(session.run_id, session.task_id, session.attempt_id),
                            min(self.config.bridge.step_timeout_s, remaining))
                    if sampler is not None:
                        sampling = sampler.result
                    cold, raw = result.cold_start, result.parsed
                    if result.transport_error is not None:
                        code = "E-11" if "timed out" in result.transport_error.lower() else "E-10"
                        raise CallFailure(code, "tool transport timed out" if code == "E-11" else
                                          "tool transport failed", failed=True)
                    if not isinstance(raw, dict):
                        raise CallFailure("E-16", "tool returned no JSON object", failed=True, check="Q1")
                    if raw.get("status") == "stub" or "error" in raw:
                        oom = "out of memory" in str(raw.get("error", "")).lower()
                        raise CallFailure("E-06", "tool returned stub or error", failed=True,
                                          check="Q1", subcode="oom" if oom else None)
                    if await anyio.to_thread.run_sync(self.sessions.expire, session):
                        raise CallFailure("E-11", "session deadline exceeded", failed=True)
                    await post_guard(session, tool_name, raw)
                    records, mapping = await anyio.to_thread.run_sync(partial(commit_outputs,
                        session, self.sessions.directory(session), self.bridge.temp_root, step,
                        tool_name, tool, raw, raw_args, self.sessions.inputs[session.session],
                        self.sessions.artifacts[session.session]))
                    mapping.update({path: handle for handle, path in sources.items()})
                    observation = self._success(public_alias, step, self.public_result(raw, mapping), records)
            status, error = "SUCCEEDED", None
        except CallFailure as exc:
            error, status = exc.error, "FAILED" if exc.failed else "REJECTED"
            observation = observation_error(public_alias, step, error, failed=exc.failed)
            if exc.check:
                events.append(GuardEvent(guard="scope" if exc.check == "S0" else
                                         "pre" if exc.check == "P1" else "post", check=exc.check,
                                         code=error.code, action="reject", enforced=True,
                                         source=error.source, message=error.message, detail={}))
        except (TimeoutError, ConnectionError) as exc:
            error, status = make_error("E-11" if isinstance(exc, TimeoutError) else "E-10",
                                      "tool transport failed"), "FAILED"
            observation = observation_error(public_alias, step, error, failed=True)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError):
            error, status = make_error("E-16", "tool output or audit storage is unavailable"), "FAILED"
            observation = observation_error(public_alias, step, error, failed=True)
        if status != "SUCCEEDED" and records:
            try:
                await anyio.to_thread.run_sync(discard_outputs, records, self.sessions.directory(session))
            except (OSError, ValueError):
                pass
            records = []
        return await self._record(session, public_alias, tool_name, step, raw_args, resolved, raw,
                                  records, events, shadow, status, error, observation, started,
                                  time.monotonic() - tick, lock_wait, cold, sampling, executed)

    def _gateway(self, alias: str, session: Session) -> dict:
        if alias == "meta_inspect_scene":
            return {"inputs": [{"handle": r.handle, "role": r.role, "modality": r.declared.modality,
                                "pixel_size_m": r.declared.pixel_size_m, "width": r.file.width,
                                "height": r.file.height, "bands": r.file.bands, "crs": r.file.crs,
                                "georeferenced": r.file.crs is not None}
                               for r in self.sessions.inputs[session.session]]}
        if alias == "ledger_list_artifacts":
            return {"artifacts": [{"handle": a.handle, "kind": a.kind, "producer_tool": a.producer.tool,
                                   "step": a.producer.step_idx, "class_schema": a.class_schema,
                                   "feature_count": a.feature_count, "valid_empty": a.valid_empty}
                                  for a in self.sessions.artifacts[session.session].values()]}
        raise CallFailure("E-01", "tool is not implemented yet (T10)", check="P1")

    @staticmethod
    def _success(alias: str, step: int, result: dict, records: list) -> dict:
        value = {"schema_version": "1.0", "status": "ok", "tool": alias, "step": step, "result": result,
                 "artifacts": [{"handle": r.handle, "kind": r.kind, "valid_empty": r.valid_empty} for r in records],
                 "notes": []}
        Observation.model_validate(value)
        return value

    async def _record(self, session, alias, tool, step, args, resolved, raw, records, events, shadow,
                      status, error, observation, started, runtime, lock_wait, cold, sampling, executed):
        registered = self.sessions.artifacts[session.session]
        combined = {**registered, **{a.handle: a for a in records}}
        directory = self.sessions.directory(session)
        try:
            record = ToolCallRecord(call_id=call_id(step), step_idx=step,
                scope=Scope(run_id=session.run_id, task_id=session.task_id,
                            attempt_id=session.attempt_id, session=session.session),
                group=session.group, profile=session.profile, tool_alias=alias, tool=tool,
                llm_raw_args=args, resolved_args=resolved if executed else None, bindings=[], status=status,
                executed=executed, idempotent_of=None, error=error, guard_events=events,
                shadow_events=shadow, raw_output=raw, outputs=[r.handle for r in records],
                observation=observation, metrics=CallMetrics(
                    started_at=started, ended_at=utc_now_iso(), runtime_s=runtime, lock_wait_s=lock_wait,
                    cold_start=cold, peak_vram_mb=sampling.get("peak_vram_mb"),
                    vram_baseline_mb=sampling.get("vram_baseline_mb"), peak_rss_mb=sampling.get("peak_rss_mb"),
                    cache_hit=False), cache_key=None, idempotency_key=None)
            if records:
                await anyio.to_thread.run_sync(disk.write_json, disk.child(directory, "artifacts.json"),
                                              [a.model_dump(mode="json") for a in combined.values()])
            await anyio.to_thread.run_sync(disk.append_jsonl, disk.child(directory, "calls.jsonl"),
                                          self.redact_secrets(record.model_dump(mode="json")))
        except (OSError, ValueError, TypeError):
            if records:
                try:
                    await anyio.to_thread.run_sync(discard_outputs, records, directory)
                    await anyio.to_thread.run_sync(disk.write_json, disk.child(directory, "artifacts.json"),
                                                  [a.model_dump(mode="json") for a in registered.values()])
                except (OSError, ValueError):
                    # Orphans remain unreachable; load() exposes only calls
                    # with a durable SUCCEEDED record.
                    pass
            # Disk-full paths may prevent even the failure record. Return no
            # handles and stop this session from issuing more tool side effects.
            if session.state in {"open", "submitted"}:
                session.state = "infra_aborted"
                session.state_history.append(StateTransition(state="infra_aborted", at=utc_now_iso(),
                                                              reason="audit storage failure"))
            try:
                await anyio.to_thread.run_sync(self.sessions.persist, session)
            except OSError:
                pass
            return observation_error(alias, step, make_error("E-16", "audit record could not be persisted"), failed=True)
        self.sessions.artifacts[session.session] = combined
        self.sessions.calls[session.session].append(record)
        return observation
