"""Scoped P1/S0 → pre hook → replay/cache → Bridge → Q1–Q5 → durable call."""

import copy
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager, nullcontext
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import anyio

from ddagent.config import GatewayConfig
from ddagent.contracts.loader import Contracts
from ddagent.dora_bridge.base import Bridge
from ddagent.dora_bridge.normalize import normalize_tool_arguments
from ddagent.dora_bridge.paths import session_directory
from ddagent.gateway.cache import PerceptionCache, metadata
from ddagent.gateway.idempotency import idempotency_key, lookup
from ddagent.gateway.monitor import ResourceSampler
from ddagent.gateway.parameters import validate_args
from ddagent.gateway.schema_profiles import exposed_names, strict_schemas
from ddagent.gateway.sessions import NewSession, SessionConflict, SessionStore, public_context
from ddagent.gateway.transactions import begin as begin_transaction
from ddagent.gateway.transactions import failed_record
from ddagent.guards.fields import valid_field
from ddagent.guards.post import check_outputs, event
from ddagent.guards.pre import PreContext, resolve_records, run_pre_guard
from ddagent.guards.profiles import load_profile
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.ids import call_id, looks_like_raw_path, session_dir_id
from ddagent.ledger import store as disk
from ddagent.ledger.handles import HandleRegistry, commit_outputs, discard_outputs
from ddagent.ledger.ledger import Ledger
from ddagent.schemas.calls import CallMetrics, Observation, ToolCallRecord
from ddagent.schemas.common import Scope
from ddagent.schemas.errors import ErrorObject, GuardEvent, make_error
from ddagent.schemas.session import Session, StateTransition
from ddagent.schemas.tool_contracts import ToolContract
from ddagent.timeutil import parse_iso, utc_now_iso


class CallFailure(Exception):
    def __init__(self, code: str, message: str, *, check: str | None = None,
                 failed: bool = False, subcode: str | None = None,
                 error: ErrorObject | None = None, hint: dict | None = None):
        self.error = error or make_error(code, message, **({"subcode": subcode} if subcode else {}))
        self.check, self.failed = check, failed
        self.hint = hint


@asynccontextmanager
async def service_for_call(bridge: Bridge, tool: str,
                           activate: Callable[[Bridge], Awaitable[None]] | None = None) -> AsyncIterator[int | None]:
    """Map SDK initialization failures before entering the tool/output stage."""
    async with AsyncExitStack() as stack:
        try:
            if activate is not None:
                await activate(bridge)
            pid = await stack.enter_async_context(bridge.service(tool))
        except TimeoutError:
            raise CallFailure("E-11", "tool service initialization timed out", failed=True) from None
        except Exception:
            raise CallFailure("E-10", "tool service initialization failed", failed=True) from None
        yield pid


def observation_error(alias: str, step: int, error: ErrorObject, *, failed: bool = False) -> dict:
    value = {"schema_version": "1.0", "status": "failed" if failed else "rejected", "tool": alias, "step": step,
             "error": error.model_dump(mode="json", exclude_none=True)}
    if failed:
        value["result"] = None
    Observation.model_validate(value)
    return value


class Executor:
    def __init__(self, config: GatewayConfig, contracts: Contracts, sessions: SessionStore, bridge: Bridge, *,
                 internal_replay: bool = False, activate_bridge: Callable[[Bridge], Awaitable[None]] | None = None) -> None:
        if contracts.version == 2 and contracts.contracts_sha256 != sessions.contracts.contracts_sha256:
            raise ValueError("v2 executor and session contracts must match")
        self.config, self.contracts, self.sessions, self.bridge = config, contracts, sessions, bridge
        self.activate_bridge = activate_bridge
        # Only an in-process evaluator can opt in. The HTTP app never sets it.
        self.profiles = {name: load_profile(config, name, internal_replay=internal_replay)
                         for name in ("base", "bind", "full", "replay")}
        self.cache = PerceptionCache(sessions.paths, contracts, dora_root=sessions.project_root / "third_party/DORA")
        self.schemas, self.gateway_schemas = strict_schemas(contracts, config.demo.enabled)
        self.exposed = frozenset(exposed_names(config, contracts))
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

    def public_tool_result(self, tool: ToolContract, args: dict, raw: dict, mapping: dict[str, str]) -> dict:
        result = self.public_result(raw, mapping)
        for name, param in tool.params.items():
            if (param.kind == "field_path" and name in raw
                    and raw[name] == args.get(name, param.default)
                    and valid_field(raw[name], optional=not param.required)):
                # Restore only exact, validated echoed fields after ordinary
                # redaction; arbitrary tool strings and paths remain hidden.
                result[name] = self.redact_secrets(raw[name])
        return result

    async def handle_call(self, alias: str, arguments: dict) -> dict:
        public_alias = self.redact_secrets(alias) if re.fullmatch(r"[A-Za-z0-9_]{1,128}", alias) else "unknown"
        if alias == "task_open":
            schema = self.gateway_schemas.get(alias)
            if alias not in self.exposed or schema is None or not validate_args(arguments, schema):
                return observation_error(public_alias, 0, make_error("E-01", "demo tool is disabled or arguments are invalid"))
            if arguments["task_id"] not in self.config.demo.task_ids:
                return observation_error(public_alias, 0, make_error("E-05", "task is not in the demo whitelist"))
            try:
                session, _ = await self.sessions.create(NewSession(
                    run_id=self.config.demo.run_id_prefix + "-" + utc_now_iso()[:10].replace("-", ""),
                    task_id=arguments["task_id"], group="DEMO", split="dev", client="agentarts_demo"))
                arguments = {**arguments, "session": session.session}
            except SessionConflict:
                return observation_error(public_alias, 0, make_error("E-11", "demo task already has an active or completed session"))
            except (ValueError, OSError, KeyError, TypeError):
                return observation_error(public_alias, 0, make_error("E-16", "demo task cannot be opened"), failed=True)
        session = self.sessions.get(arguments.get("session"))
        if session is None:
            if self.config.mcp.expose_tools is not None and alias not in self.exposed:
                return observation_error(public_alias, 0, make_error("E-01", "tool is not exposed"))
            return observation_error(public_alias, 0, make_error("E-05", "unknown session"))
        return await self.call_in_session(session, alias, public_alias, arguments)

    async def call_in_session(self, session: Session, alias: str, public_alias: str, arguments: dict) -> dict:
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
        bindings = []
        executed, cold, lock_wait = False, False, 0.
        sampling = {}
        idem_key, replay_of, cache_key, cache_payload, hit = None, None, None, None, None
        cache_hit = False
        try:
            await anyio.to_thread.run_sync(self.sessions.persist, session)
            if await anyio.to_thread.run_sync(self.sessions.expire, session):
                raise CallFailure("E-11", "session already submitted" if session.state == "submitted" else
                                  "session is expired or not open")
            if self.config.mcp.expose_tools is not None and alias not in self.exposed:
                raise CallFailure("E-01", "tool is not exposed", check="P1")
            try:
                # Check the original payload too, before recursive normalization.
                if len(canonical_json(arguments).encode("utf-8")) > self.config.budgets.max_args_bytes:
                    raise ValueError("arguments too large")
                raw_args = normalize_tool_arguments({k: v for k, v in arguments.items() if k != "session"})
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise CallFailure("E-01", "invalid or oversized arguments", check="P1") from None
            schema = self.schemas.get(alias) or self.gateway_schemas.get(alias)
            tool = self.contracts.tools.get(tool_name)
            sources = {r.handle: r.abs_path for r in self.sessions.inputs[session.session]}
            sources.update({handle: a.path for handle, a in self.sessions.artifacts[session.session].items()})
            path_params = [p for p in self.contracts.path_params(tool_name)
                           if raw_args.get(p) is not None] if tool else []
            registry = HandleRegistry(self.sessions.inputs[session.session], self.sessions.artifacts[session.session])
            profile = self.profiles[session.profile]
            ctx = PreContext(tool, raw_args, resolve_records(raw_args, tool, registry,
                allow_raw_paths=profile.allow_raw_paths), registry, self.contracts, session,
                frozenset(c.call_id for c in self.sessions.calls[session.session] if c.status == "SUCCEEDED"),
                schema=schema, allow_raw_paths=profile.allow_raw_paths,
                product_submission=bool(self.config.product) and alias == "task_submit_answer",
                calls=self.sessions.calls[session.session], public_metadata=self.sessions.task(session).metadata)
            # Sample receipt identity without interpreting any rule. Pure S0
            # consumes these errors at its fixed position after P1.
            for name, receipt in ctx.records.items():
                try:
                    path = receipt.abs_path if receipt.handle.startswith("@in.") else receipt.path
                    root = (self.sessions.paths.data_public if receipt.handle.startswith("@in.")
                            else self.sessions.directory(session))
                    checked = disk.child(root, *Path(path).relative_to(root).parts)
                    if not checked.is_file():
                        ctx.scope_errors[name] = "handle file is unavailable"
                    elif await anyio.to_thread.run_sync(sha256_file_uncached, checked) != receipt.sha256:
                        ctx.scope_errors[name] = "handle file no longer matches its receipt"
                except (OSError, ValueError):
                    ctx.scope_errors[name] = "handle path identity is invalid"
            if (tool and tool.vector_result == "filter_by_area" and "vector_path" in ctx.records
                    and not ctx.scope_errors):
                from ddagent.guards.vectors import pixel_sizes
                from ddagent.schemas.ledger import Artifact
                receipt = ctx.records["vector_path"]
                if isinstance(receipt, Artifact) and receipt.kind == "vector":
                    ctx.vector_pixel_sizes.extend(await anyio.to_thread.run_sync(pixel_sizes, receipt.path))
            pre = run_pre_guard(ctx, profile)
            resolved, events, shadow, bindings = pre.resolved_args, pre.guard_events, pre.shadow_events, pre.bindings
            if pre.error:
                raise CallFailure(pre.error.code, pre.error.message, error=pre.error, hint=pre.hint)
            if tool is None:
                if alias == "task_submit_answer":
                    from ddagent.gateway.submission import submit
                    if self.config.product:
                        from ddagent.product.fields import valid_submission
                        if not valid_submission(raw_args["answer"], raw_args["evidence"]):
                            raise CallFailure("E-01", "提交须符合案例固定报告字段及类型。", check="P1")
                    _, observation = await anyio.to_thread.run_sync(partial(submit, self.sessions, session,
                        self.redact_secrets(raw_args["answer"]), self.redact_secrets(raw_args["evidence"]),
                        step=step, started=started))
                    return observation
                raw = self._gateway(alias, session)
                observation = self._success(public_alias, step,
                    self.public_result(raw, {path: handle for handle, path in sources.items()}), [])
            else:
                identity_args = ({"values": resolved, "scalar_sources": raw_args} if tool.scalar_flow else resolved)
                idem_key = idempotency_key(session.session, tool_name, identity_args)
                replay = lookup(self.sessions.calls[session.session], idem_key)
                if replay is not None:
                    replay_of, raw = replay.call_id, copy.deepcopy(replay.raw_output)
                    observation = copy.deepcopy(replay.observation)
                else:
                    cache_payload = (await anyio.to_thread.run_sync(self.cache.payload, tool_name, resolved)
                                     if self.config.cache.enabled else None)
                    if cache_payload is not None:
                        cache_key = sha256_text(canonical_json(cache_payload))
                        hit = await anyio.to_thread.run_sync(self.cache.materialize, cache_key, cache_payload,
                            self.sessions.directory(session), call_id(step))
                    cache_hit = hit is not None
                    if hit is not None:
                        raw = hit.raw
                    else:
                        waiting = time.monotonic()
                        now = parse_iso(utc_now_iso())
                        deadline = min(parse_iso(session.deadline_at),
                                       now + timedelta(seconds=self.config.bridge.step_timeout_s))
                        phase = "bridge lock"
                        try:
                            with anyio.fail_after((deadline - now).total_seconds()) as scope:
                                try:
                                    # Ownership extends through durable _record(), including rollback.
                                    await stack.enter_async_context(self.bridge.locked())
                                finally:
                                    lock_wait = time.monotonic() - waiting
                                if parse_iso(utc_now_iso()) >= deadline:
                                    raise TimeoutError
                                phase = "tool service initialization"
                                async with service_for_call(self.bridge, tool_name, self.activate_bridge) as pid:
                                    with (ResourceSampler(0, pid, interval_s=self.config.monitor.sample_ms / 1000)
                                          if tool.gpu else nullcontext()) as sampler:
                                        # Some hosts suspend their event-loop clock during sleep.
                                        remaining = min(scope.deadline - anyio.current_time(),
                                                        (deadline - parse_iso(utc_now_iso())).total_seconds())
                                        if remaining <= 0:
                                            raise TimeoutError
                                        phase = "tool transport"
                                        executed = True
                                        result = await self.bridge.call(tool_name, resolved,
                                            session_dir_id(session.run_id, session.task_id, session.attempt_id),
                                            remaining)
                                    if sampler is not None:
                                        sampling = sampler.result
                                    cold, raw = result.cold_start, result.parsed
                                if parse_iso(utc_now_iso()) >= deadline or anyio.current_time() >= scope.deadline:
                                    raw = None
                                    raise TimeoutError
                        except TimeoutError:
                            await anyio.to_thread.run_sync(self.sessions.expire, session)
                            raise CallFailure("E-11", f"{phase} timed out", failed=True) from None
                        if result.transport_error is not None:
                            code = "E-11" if "timed out" in result.transport_error.lower() else "E-10"
                            raise CallFailure(code, "tool transport timed out" if code == "E-11" else
                                              "tool transport failed", failed=True)
                    if await anyio.to_thread.run_sync(self.sessions.expire, session):
                        raise CallFailure("E-11", "session deadline exceeded", failed=True)
                    try:
                        canonical_json(raw)
                    except (ValueError, TypeError):
                        # A native arithmetic overflow can emit Infinity. Keep
                        # a serializable failure record instead of treating the
                        # unencodable raw object as an audit-disk failure.
                        raw = None
                        raise CallFailure("E-16", "tool output is not finite JSON", failed=True, check="Q1") from None
                    registry = HandleRegistry(self.sessions.inputs[session.session], self.sessions.artifacts[session.session])
                    source_root = hit.directory if hit else session_directory(self.bridge.temp_root,
                        session_dir_id(session.run_id, session.task_id, session.attempt_id))
                    post_args = {**resolved, **{p: ctx.records[p].handle if p in ctx.records else raw_args[p]
                                               for p in path_params}}
                    post = await anyio.to_thread.run_sync(partial(check_outputs, self.contracts, tool_name, raw,
                        session=session, step=step, args=post_args, registry=registry, source_root=source_root,
                        started_at=parse_iso(result.started_at if executed else started).timestamp(),
                        mtime_tolerance_s=self.config.bridge.mtime_tolerance_s,
                        cache_hashes=hit.hashes if hit else None, cache_key=cache_key))
                    events.extend(post.events)
                    if post.error:
                        raise CallFailure(post.error.code, post.error.message, failed=True, subcode=post.error.subcode)
                    if hit and any(metadata(a) != hit.metadata[a.output_key] for a in post.artifacts):
                        raise CallFailure("E-16", "cached metadata failed validation", failed=True, check="Q2")
                    records, mapping = await anyio.to_thread.run_sync(
                        commit_outputs, self.sessions.directory(session), step, post)
                    mapping.update({path: handle for handle, path in sources.items()})
                    observation = self._success(public_alias, step, self.public_tool_result(tool, resolved, raw, mapping), records)
                    if profile.pre_enforce & {f"P{i}" for i in range(2, 9)}:
                        # Rule messages/details contain handles and numbers,
                        # never filesystem paths. Preserve typed event fields.
                        observation["notes"] = [e.model_dump(mode="json") for e in events if e.action != "reject"]
                    Observation.model_validate(observation)
            status, error = "REPLAYED" if replay_of else "SUCCEEDED", None
        except CallFailure as exc:
            error, status = exc.error, "FAILED" if exc.failed else "REJECTED"
            observation = observation_error(public_alias, step, error, failed=exc.failed)
            if exc.hint is not None:
                observation["hint"] = exc.hint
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
            message = "未完成，工具输出或审计记录写入失败。" if self.config.product else "tool output or audit storage is unavailable"
            error, status = make_error("E-16", message), "FAILED"
            observation = observation_error(public_alias, step, error, failed=True)
            events.append(event("Q5", "E-16", "reject", error.message))
        if hit:
            try:
                await anyio.to_thread.run_sync(self.cache.cleanup, hit.directory)
            except (OSError, ValueError):
                error, status = make_error("E-16", "cached output staging could not be finalized"), "FAILED"
                observation = observation_error(public_alias, step, error, failed=True)
                events.append(event("Q5", "E-16", "reject", error.message))
        if status != "SUCCEEDED" and records:
            try:
                await anyio.to_thread.run_sync(discard_outputs, records, self.sessions.directory(session))
            except (OSError, ValueError):
                pass
            records = []
        if status in {"FAILED", "REJECTED"} and self.profiles[session.profile].pre_enforce & {f"P{i}" for i in range(2, 9)}:
            notes = [e.model_dump(mode="json") for e in events if e.action in {"rewrite", "warn"}]
            if notes:
                observation["notes"] = notes
        return await self._record(session, public_alias, tool_name, step, raw_args, resolved, raw,
                                  records, bindings, events, shadow, status, error, observation, started,
                                  time.monotonic() - tick, lock_wait, cold, sampling, executed,
                                  idem_key, replay_of, cache_key, cache_payload, cache_hit)

    def _gateway(self, alias: str, session: Session) -> dict:
        if alias == "task_open":
            from ddagent.agent.dora_compat import answer_fields_hint
            task = self.sessions.task(session)
            context = public_context(task)
            if self.config.product:
                hint = ("固定报告字段：" + "、".join(task.answer_fields)
                        + "。未计算填 null；可选 truck_trips_count、model_summary。")
            else:
                hint = answer_fields_hint(task.answer_fields, task.answer_format)
            return {"session": session.session, "question": context["question"], "metadata": context["metadata"],
                    "answer_fields_hint": hint}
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

    async def _record(self, session, alias, tool, step, args, resolved, raw, records, bindings, events, shadow,
                      status, error, observation, started, runtime, lock_wait, cold, sampling, executed,
                      idem_key, replay_of, cache_key, cache_payload, cache_hit):
        registered = self.sessions.artifacts[session.session]
        combined = {**registered, **{a.handle: a for a in records}}
        directory = self.sessions.directory(session)
        staging, appended = None, False
        record = None
        journal = disk.child(directory, "output_pending.json")
        calls_file = disk.child(directory, "calls.jsonl")
        offset = calls_file.stat().st_size if calls_file.exists() else 0
        try:
            # Validate the whole prospective ledger without exposing handles.
            Ledger(HandleRegistry(self.sessions.inputs[session.session], dict(registered))).register(records)
            record = ToolCallRecord(call_id=call_id(step), step_idx=step,
                scope=Scope(run_id=session.run_id, task_id=session.task_id,
                            attempt_id=session.attempt_id, session=session.session),
                group=session.group, profile=session.profile, tool_alias=alias, tool=tool,
                llm_raw_args=args, resolved_args=resolved if executed else None,
                bindings=bindings, status=status,
                executed=executed, idempotent_of=replay_of, error=error, guard_events=events,
                shadow_events=shadow, raw_output=raw, outputs=[r.handle for r in records],
                observation=observation, metrics=CallMetrics(
                    started_at=started, ended_at=utc_now_iso(), runtime_s=runtime, lock_wait_s=lock_wait,
                    cold_start=cold, peak_vram_mb=sampling.get("peak_vram_mb"),
                    vram_baseline_mb=sampling.get("vram_baseline_mb"), peak_rss_mb=sampling.get("peak_rss_mb"),
                    cache_hit=cache_hit), cache_key=cache_key, idempotency_key=idem_key)
            if records and executed and cache_key:
                staging = await anyio.to_thread.run_sync(self.cache.prepare, cache_key, cache_payload, raw, records)
            if records:
                await anyio.to_thread.run_sync(begin_transaction, directory,
                    self.redact_secrets(record.model_dump(mode="json")), offset, staging,
                    self.config.product is not None)
                if staging is not None:
                    self.cache.uncommitted.add(cache_key)
                await anyio.to_thread.run_sync(disk.write_json, disk.child(directory, "artifacts.json"),
                                              [a.model_dump(mode="json") for a in combined.values()])
                await anyio.to_thread.run_sync(disk.write_json, disk.child(directory, "ledger.json"),
                                              [a.model_dump(mode="json") for a in combined.values()])
            await anyio.to_thread.run_sync(disk.append_jsonl, calls_file,
                                          self.redact_secrets(record.model_dump(mode="json")))
            appended = True
            if staging is not None:
                await anyio.to_thread.run_sync(self.cache.publish, staging, cache_key)
            if records:
                await anyio.to_thread.run_sync(journal.unlink)
            self.cache.uncommitted.discard(cache_key)
        except (OSError, ValueError, TypeError):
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
            # Rollback steps are independent. Retain the durable journal if any
            # step fails, so load() can finish rollback after storage recovers.
            restore_tail = appended or (journal.exists() and calls_file.exists())
            rollback_ok, tail_ok = True, not restore_tail
            operations = []
            if restore_tail:
                operations.append((disk.truncate_jsonl, calls_file, offset))
            if staging is not None and staging.exists():
                operations.append((self.cache.cleanup, staging))
            if staging is not None:
                operations.append((self.cache.remove, cache_key))
            if records:
                operations.append((discard_outputs, records, directory))
                for filename in ("artifacts.json", "ledger.json"):
                    operations.append((disk.write_json, disk.child(directory, filename),
                                       [a.model_dump(mode="json") for a in registered.values()]))
            for operation in operations:
                try:
                    await anyio.to_thread.run_sync(*operation)
                    if operation[0] is disk.truncate_jsonl:
                        tail_ok = True
                except (OSError, ValueError, TypeError):
                    rollback_ok = False
            failure = failed_record(record, product=self.config.product is not None) if record is not None else None
            if failure is not None and tail_ok:
                try:
                    await anyio.to_thread.run_sync(disk.append_jsonl, calls_file,
                        self.redact_secrets(failure.model_dump(mode="json")))
                    self.sessions.calls[session.session].append(failure)
                except (OSError, ValueError, TypeError):
                    rollback_ok = False
            if rollback_ok:
                try:
                    await anyio.to_thread.run_sync(partial(journal.unlink, missing_ok=True))
                    self.cache.uncommitted.discard(cache_key)
                except OSError:
                    pass  # The journal remains authoritative until recovery.
            return failure.observation if failure is not None else observation_error(alias, step,
                make_error("E-16", "未完成，写入失败。" if self.config.product else
                           "output transaction could not be persisted"), failed=True)
        registered.update({a.handle: a for a in records})
        self.sessions.calls[session.session].append(record)
        return observation
