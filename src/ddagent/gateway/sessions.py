"""Session lifecycle and input receipts; runtime never imports manifest generators."""

import asyncio
import os
import re
from datetime import timedelta
from pathlib import Path
from typing import Literal

import anyio

from ddagent.config import GatewayConfig, PathsConfig
from ddagent.contracts.loader import load_contracts
from ddagent.data.io import contained_path, image_relative, read_json
from ddagent.dora_bridge.paths import unaliased_child
from ddagent.gateway.answer_transactions import recover as recover_answer_transaction
from ddagent.gateway.transactions import recover as recover_output_transaction
from ddagent.guards.frames import input_frame
from ddagent.hashing import sha256_file, sha256_file_uncached, sha256_text
from ddagent.ids import new_session_token, next_attempt_id, session_dir_id
from ddagent.ledger import store as disk
from ddagent.ledger.handles import HandleRegistry
from ddagent.ledger.ledger import Ledger
from ddagent.prereg.verify import verify
from ddagent.raster.inspect import inspect_raster, inspect_vector
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.common import AttemptId, Client, FixedModel, Group, RunId, TaskId
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.public_task import PublicTask
from ddagent.schemas.replay import LlmUsage, RunIndexLine
from ddagent.schemas.session import DeclaredInput, InputRecord, Session, StateTransition
from ddagent.schemas.submit import SubmitRecord
from ddagent.timeutil import parse_iso, utc_now_iso


class SessionConflict(ValueError):
    """An existing scope or a preregistration gate prevents creation."""


class NewSession(FixedModel):
    run_id: RunId
    task_id: TaskId
    group: Group
    split: Literal["dev", "test"] = "dev"
    client: Client = "local_runner"
    attempt_id: AttemptId | None = None
    preregistration: str | None = None
    preregistration_sha256: str | None = None


def public_context(task: PublicTask) -> dict:
    return {key: getattr(task, key) for key in
            ("task_id", "question", "metadata", "answer_fields", "answer_format")}


def _assert_public(value: object) -> None:
    if isinstance(value, dict):
        if set(value) & {"tasks", "trajectory", "tools", "final_answer", "eval_spec", "expected_trajectory"}:
            raise ValueError("public manifest contains protected fields")
        for item in value.values():
            _assert_public(item)
    elif isinstance(value, list):
        for item in value:
            _assert_public(item)


def input_records(task: PublicTask, root: Path) -> list[InputRecord]:
    records = []
    for handle, ref in sorted(task.input_handles.items()):
        path = contained_path(root, image_relative(ref.rel_path))
        node = task.metadata["input_data"]
        for segment in ref.keypath[:-1]:
            node = node[int(segment)] if isinstance(node, list) else node[segment]
        if not isinstance(node, dict):
            node = {}
        declared = DeclaredInput(**{key: node.get(key) for key in DeclaredInput.model_fields})
        vector = path.suffix.lower() in {".json", ".geojson", ".shp", ".gpkg"}
        header = inspect_vector(path) if vector else inspect_raster(path)
        frame = input_frame(handle, header, vector=vector)
        records.append(InputRecord(handle=handle, role=ref.role, rel_path=ref.rel_path,
                                   abs_path=str(path), sha256=sha256_file(path),
                                   declared=declared, file=header, frame=frame))
    return records


class SessionStore:
    def __init__(self, gateway: GatewayConfig, paths: PathsConfig, *, project_root: Path | None = None,
                 internal_replay: bool = False) -> None:
        self.gateway, self.paths = gateway, paths
        self.project_root = (project_root or Path.cwd()).resolve()
        # Only the isolated evaluator constructs this capability. No HTTP input
        # or group/profile spelling may grant the stage-1-only R-gold gate.
        self.internal_replay = internal_replay
        self.sessions: dict[str, Session] = {}
        self.inputs: dict[str, list[InputRecord]] = {}
        self.artifacts: dict[str, dict[str, Artifact]] = {}
        self.calls: dict[str, list[ToolCallRecord]] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.run_locks: dict[str, asyncio.Lock] = {}
        self._creation_lock = asyncio.Lock()
        self._creating: dict[str, Path] = {}
        self.submits: dict[str, list[SubmitRecord]] = {}
        self.usage: dict[str, LlmUsage] = {}
        self.tasks: dict[str, PublicTask] = {}
        self.contracts = load_contracts(gateway.contracts)
        from ddagent.envsnap import EnvironmentCollector
        self.environment = EnvironmentCollector(self, self.contracts)

    def redact(self, value):
        if isinstance(value, dict):
            return {self.redact(k): self.redact(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.redact(v) for v in value]
        if isinstance(value, str):
            for name in (self.gateway.auth.agent_token_env, self.gateway.auth.admin_token_env,
                         self.gateway.auth.signing_secret_env):
                secret = os.environ.get(name, "")
                if secret:
                    value = value.replace(secret, "[redacted]")
        return value

    def task(self, session: Session) -> PublicTask:
        if session.session not in self.tasks:
            self.tasks[session.session] = PublicTask.model_validate(read_json(
                disk.child(self.directory(session), "public_task.json")))
        return self.tasks[session.session]

    def directory(self, session: Session) -> Path:
        if session.session in self._creating:
            return self._creating[session.session]
        return disk.child(self.paths.runs_root, session.run_id, session.task_id, session.attempt_id)

    def _quarantine_creation(self, directory: Path, reason: str) -> None:
        """Retain unpublished bytes and a diagnostic; never infer a successful session."""
        recovery = disk.child(self.paths.runs_root, "_session_recovery")
        recovery.mkdir(exist_ok=True)
        relative = directory.relative_to(self.paths.runs_root).as_posix()
        prefix = sha256_text(relative)[:24]
        number = 0
        destination = disk.child(recovery, f"{prefix}-{number}")
        while destination.exists():
            number += 1
            destination = disk.child(recovery, f"{prefix}-{number}")
        # Journal intent first: a failed move is retried by the next load.
        disk.append_jsonl(disk.child(recovery, "events.jsonl"),
                          {"at": utc_now_iso(), "source": relative,
                           "quarantine": destination.name, "reason": reason})
        disk.replace(directory, destination)

    def get(self, token: str) -> Session | None:
        return self.sessions.get(token) if isinstance(token, str) else None

    def persist(self, session: Session) -> None:
        disk.write_json(disk.child(self.directory(session), "session.json"), session.model_dump(mode="json"))

    def transition(self, session: Session, state: str, reason: str) -> None:
        allowed = {"open": {"submitted", "expired", "aborted", "infra_aborted"},
                   "submitted": {"closed", "infra_aborted"}}
        if state == session.state:
            return
        if state not in allowed.get(session.state, set()):
            raise SessionConflict("invalid session state transition")
        old = session.model_copy(deep=True)
        session.state = state
        session.state_history.append(StateTransition(state=state, at=utc_now_iso(), reason=reason))
        try:
            self.persist(session)
        except BaseException:
            session.state, session.state_history = old.state, old.state_history
            raise

    def expire(self, session: Session) -> bool:
        if session.state == "open" and parse_iso(utc_now_iso()) >= parse_iso(session.deadline_at):
            self.transition(session, "expired", "deadline")
        return session.state != "open"

    def _indexed_attempts(self, run: Path) -> set[tuple[str, str]]:
        index = disk.child(run, "index.jsonl")
        entries = [RunIndexLine.model_validate_json(row) for row in
                   index.read_text(encoding="utf-8").splitlines()] if index.exists() else []
        if any(entry.run_id != run.name for entry in entries):
            raise ValueError("committed index scope mismatch")
        return {(entry.task_id, entry.attempt_id) for entry in entries}

    def load(self) -> None:
        """Recover interrupted attempts as infrastructure failures, preserving records."""
        self.paths.runs_root.mkdir(parents=True, exist_ok=True)
        for run in sorted(self.paths.runs_root.iterdir()):
            if run.name == "_session_recovery":
                disk.child(self.paths.runs_root, run.name)
                continue
            if not run.is_dir():
                continue
            run = disk.child(self.paths.runs_root, run.name)
            indexed = self._indexed_attempts(run)
            for task in sorted(run.iterdir()):
                if not task.is_dir():
                    continue
                task = disk.child(run, task.name)
                for attempt in sorted(task.iterdir()):
                    if not attempt.is_dir():
                        continue
                    attempt = disk.child(task, attempt.name)
                    if re.fullmatch(r"_creating-s-[0-9a-f]{16}", attempt.name):
                        self._quarantine_creation(attempt, "unpublished_creation")
                        continue
                    if not disk.child(attempt, "session.json").exists():
                        if (task.name, attempt.name) in indexed:
                            raise ValueError("missing committed session state (run index evidence)")
                        # T07 legacy failure shape: only inputs and interrupted
                        # atomic-write temporaries, with no committed evidence.
                        entries = list(attempt.iterdir())
                        if not re.fullmatch(r"a[1-9][0-9]*", attempt.name) or any(not p.is_file() or (p.name != "inputs.json" and
                                                  not p.name.startswith(".ledger-")) for p in entries):
                            raise ValueError("missing committed session state")
                        for entry in entries:
                            # Validate identity even for hidden temporary leaves.
                            unaliased_child(attempt, entry.name)
                        self._quarantine_creation(attempt, "legacy_unpublished_creation")
                        continue
                    recovered_answer = recover_answer_transaction(attempt)
                    session = Session.model_validate(read_json(disk.child(attempt, "session.json")))
                    if self.directory(session) != attempt or session.session in self.sessions:
                        raise ValueError("persisted session scope mismatch")
                    records = [InputRecord.model_validate(row) for row in read_json(disk.child(attempt, "inputs.json"))]
                    recovered = recover_output_transaction(attempt, self.paths.cache_root, session)
                    if recovered and session.state in {"open", "submitted"}:
                        self.transition(session, "infra_aborted", "recovered unfinished output transaction")
                    calls_file = disk.child(attempt, "calls.jsonl")
                    calls = [ToolCallRecord.model_validate_json(row) for row in
                             calls_file.read_text(encoding="utf-8").splitlines()] if calls_file.exists() else []
                    succeeded = {call.call_id for call in calls if call.status == "SUCCEEDED"}
                    ledgers = []
                    for filename in ("ledger.json", "artifacts.json"):
                        ledger = disk.child(attempt, filename)
                        if ledger.exists():
                            ledgers.append({a.handle: a for a in
                                (Artifact.model_validate(row) for row in read_json(ledger)) if a.call_id in succeeded})
                    if len(ledgers) == 2 and ledgers[0] != ledgers[1]:
                        raise ValueError("committed ledger copies disagree")
                    artifacts = list(ledgers[0].values()) if ledgers else []
                    registry = HandleRegistry(records, {})
                    for artifact in sorted(artifacts, key=lambda a: (a.producer.step_idx, a.output_key)):
                        Ledger(registry).register([artifact])
                    self.sessions[session.session] = session
                    submits_file = disk.child(attempt, "submits.jsonl")
                    self.submits[session.session] = [SubmitRecord.model_validate_json(row) for row in
                        submits_file.read_text(encoding="utf-8").splitlines()] if submits_file.exists() else []
                    usage_file = disk.child(attempt, "llm_usage.json")
                    self.usage[session.session] = LlmUsage.model_validate(read_json(usage_file)) if usage_file.exists() else LlmUsage()
                    self.inputs[session.session], self.calls[session.session] = records, calls
                    # Orphaned artifacts from a crash before the call append are never exposed.
                    self.artifacts[session.session] = registry.artifacts
                    self.locks[session.session] = asyncio.Lock()
                    self.run_locks.setdefault(session.run_id, asyncio.Lock())
                    # A product report is published at successful submit. It
                    # remains readable even if the client disconnected before
                    # closing; unfinished journals were rolled back above.
                    published_case = (self.gateway.product is not None and session.state == "submitted"
                                      and any(s.verdict != "rejected" for s in self.submits[session.session])
                                      and any(c.tool_alias == "task_submit_answer" and c.status == "SUCCEEDED"
                                              for c in calls))
                    if recovered_answer or session.state in {"open", "submitted"} and not published_case:
                        self.transition(session, "infra_aborted", "gateway restarted")

    async def create(self, request: NewSession) -> tuple[Session, dict]:
        # The ID schema is deliberately broader than portable filesystem leaves.
        # Validate both BEFORE constructing even the manifest filename.
        for value in (request.run_id, request.task_id):
            disk.child(self.paths.runs_root, value)
        async with self._creation_lock:
            for session in self.sessions.values():
                if (session.run_id, session.task_id) == (request.run_id, request.task_id):
                    async with self.locks[session.session]:
                        await anyio.to_thread.run_sync(self.expire, session)
                        if session.state == "open":
                            raise SessionConflict("scope already has an open session")
            return await anyio.to_thread.run_sync(self._create, request)

    def _create(self, request: NewSession) -> tuple[Session, dict]:
        from ddagent.prereg.selection import identity, select

        binding = None
        if request.split == "test":
            replay = self.internal_replay and request.group == "RGOLD" and request.client == "rgold"
            result = verify(self.project_root, paths_config=self.gateway.paths_config, require_stage2=not replay,
                            preregistration=request.preregistration)
            if not result["ok"]:
                raise SessionConflict("test requires matching preregistration stages 1 and 2")
            selected_registration = select(self.project_root, self.paths.preregistration, request.preregistration)
            if self.contracts.version == 2 and not replay:
                try:
                    actual = self.gateway.contracts.resolve(strict=True)
                    relative = actual.relative_to(self.project_root).as_posix()
                    expected = read_json(selected_registration)["stage2"]["file_sha256"].get(relative)
                    valid = (expected == sha256_file_uncached(actual)
                             and load_contracts(actual).contracts_sha256 == self.contracts.contracts_sha256)
                except (OSError, ValueError, KeyError, TypeError):
                    valid = False
                if not valid:
                    raise SessionConflict("v2 running contracts differ from selected registration")
            binding = identity(self.project_root, selected_registration)
        elif request.preregistration is not None:
            binding = identity(self.project_root, select(self.project_root, self.paths.preregistration, request.preregistration))
        if request.preregistration_sha256 is not None and (binding is None or binding["sha256"] != request.preregistration_sha256):
            raise SessionConflict("selected registration differs from request")
        for other in self.sessions.values():
            if other.run_id == request.run_id:
                selected = disk.child(self.directory(other), "preregistration_binding.json")
                if (read_json(selected) if selected.exists() else None) != binding:
                    raise SessionConflict("run ID already bound to another registration")
        parent = disk.child(self.paths.runs_root, request.run_id, request.task_id)
        if parent.exists():
            for entry in sorted(parent.iterdir()):
                if re.fullmatch(r"_creating-s-[0-9a-f]{16}", entry.name):
                    self._quarantine_creation(disk.child(parent, entry.name), "unpublished_creation")
        existing = [p.name for p in parent.iterdir() if p.is_dir()] if parent.exists() else []
        attempt = request.attempt_id or next_attempt_id(existing)
        if (request.task_id, attempt) in self._indexed_attempts(parent.parent):
            raise SessionConflict("attempt has committed run index evidence")
        directory = disk.child(parent, attempt)
        if directory.exists():
            raise SessionConflict("attempt already exists")
        if existing:
            previous = max((s for s in self.sessions.values() if
                            (s.run_id, s.task_id) == (request.run_id, request.task_id)),
                           key=lambda s: int(s.attempt_id[1:]), default=None)
            if previous is None or previous.state != "infra_aborted" or attempt != "a2" or previous.attempt_id != "a1":
                raise SessionConflict("only one infrastructure retry as a2 is allowed")
            old_binding = disk.child(self.directory(previous), "preregistration_binding.json")
            if (read_json(old_binding) if old_binding.exists() else None) != binding:
                raise SessionConflict("retry registration differs; use a new run ID")
        elif attempt != "a1":
            raise SessionConflict("first attempt must be a1")
        bridge_id = session_dir_id(request.run_id, request.task_id, attempt)
        if any(session_dir_id(s.run_id, s.task_id, s.attempt_id) == bridge_id
               for s in self.sessions.values()):
            raise SessionConflict("scope aliases an existing Bridge session directory")
        task, task_sha256 = self.session_task(request)
        if task.task_id != request.task_id or task.split != request.split:
            raise ValueError("public manifest scope mismatch")
        records = input_records(task, self.paths.data_public)
        now = utc_now_iso()
        deadline = (parse_iso(now) + timedelta(seconds=self.gateway.budgets.session_deadline_s)).isoformat().replace("+00:00", "Z")
        session = Session(session=new_session_token(), run_id=request.run_id, task_id=request.task_id,
                          attempt_id=attempt, group=request.group,
                          profile=getattr(self.gateway.group_profiles, request.group),
                          created_at=now, deadline_at=deadline, state="open",
                          state_history=[StateTransition(state="open", at=now, reason="created")],
                          next_step=0, answer_retries_left=self.gateway.budgets.answer_retries,
                          submitted_by=None, public_task_sha256=task_sha256, client=request.client)
        staging = disk.child(parent, "_creating-" + session.session)
        staging.mkdir(parents=True, exist_ok=False)
        self._creating[session.session] = staging
        try:
            if binding is not None:
                disk.write_json(disk.child(staging, "preregistration_binding.json"), binding)
            disk.write_json(disk.child(staging, "inputs.json"), [r.model_dump(mode="json") for r in records])
            disk.write_json(disk.child(staging, "public_task.json"), self.redact(task.model_dump(mode="json")))
            self.persist(session)
            disk.replace(staging, directory)
        finally:
            self._creating.pop(session.session, None)
        self.sessions[session.session], self.inputs[session.session] = session, records
        self.locks[session.session] = asyncio.Lock()
        self.run_locks.setdefault(session.run_id, asyncio.Lock())
        self.artifacts[session.session], self.calls[session.session] = {}, []
        self.tasks[session.session] = task
        self.submits[session.session], self.usage[session.session] = [], LlmUsage()
        return session, public_context(task)

    def session_task(self, request: NewSession) -> tuple[PublicTask, str]:
        manifest = disk.child(self.paths.public_tasks, request.split, request.task_id + ".json")
        document = read_json(manifest)
        _assert_public(document)
        return PublicTask.model_validate(document), sha256_file(manifest)

    async def close(self, token: str, reason: str) -> Session | None:
        session = self.get(token)
        if session is None:
            return None
        async with self.locks[token]:
            async with self.run_locks[session.run_id]:
                return await anyio.to_thread.run_sync(self._close, session, reason)

    def _close(self, session: Session, reason: str) -> Session:
        recovered_answer = recover_answer_transaction(self.directory(session))
        if recovered_answer:
            # Recovery has withdrawn success rows and evidence. Reload these
            # containers before any final answer can enter a ReplayRecord.
            session.__dict__.update(recovered_answer.__dict__)
            self.transition(session, "infra_aborted", "recovered unfinished answer transaction")
            self.submits[session.session] = [SubmitRecord.model_validate_json(row) for row in
                disk.child(self.directory(session), "submits.jsonl").read_text(encoding="utf-8").splitlines()]
        if recover_output_transaction(self.directory(session), self.paths.cache_root, session):
            calls = disk.child(self.directory(session), "calls.jsonl")
            self.calls[session.session] = [ToolCallRecord.model_validate_json(row)
                for row in calls.read_text(encoding="utf-8").splitlines()]
            if session.state in {"open", "submitted"}:
                self.transition(session, "infra_aborted", "recovered unfinished output transaction")
        if session.state == "infra_aborted":
            calls_file = disk.child(self.directory(session), "calls.jsonl")
            self.calls[session.session] = [ToolCallRecord.model_validate_json(row) for row in
                calls_file.read_text(encoding="utf-8").splitlines()] if calls_file.exists() else []
        if session.state in {"open", "submitted"}:
            target = {"deadline": "expired", "infra_aborted": "infra_aborted", "aborted": "aborted",
                      "done": "closed" if session.state == "submitted" else "aborted"}[reason]
            if session.state == "submitted" and target not in {"closed", "infra_aborted"}:
                target = "closed"
            self.transition(session, target, reason)
        index_path = disk.child(self.paths.runs_root, session.run_id, "index.jsonl")
        entries = [RunIndexLine.model_validate_json(row) for row in
                   index_path.read_text(encoding="utf-8").splitlines()] if index_path.exists() else []
        if any((e.task_id, e.attempt_id) == (session.task_id, session.attempt_id) for e in entries):
            if not disk.child(self.directory(session), "replay_record.json").is_file():
                raise OSError("committed replay record is unavailable")
            return session
        from ddagent.gateway.replay import build
        replay = build(self, session, reason)
        disk.write_json(disk.child(self.directory(session), "replay_record.json"), replay.model_dump(mode="json"))
        calls = self.calls[session.session]
        at = session.state_history[-1].at
        entry = RunIndexLine(run_id=session.run_id, task_id=session.task_id, attempt_id=session.attempt_id,
                             group=session.group, client=session.client, state=session.state,
                             wall_s=max(0., (parse_iso(at) - parse_iso(session.created_at)).total_seconds()),
                             n_calls=len(calls), n_rejected=sum(c.status == "REJECTED" for c in calls),
                             n_failed=sum(c.status == "FAILED" for c in calls), submitted_by=session.submitted_by,
                             verdict=replay.final.verdict if replay.final else None, closed_at=at)
        disk.append_jsonl(index_path, entry.model_dump(mode="json"))
        return session
