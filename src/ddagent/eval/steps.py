"""Read-only trajectory adapters; no execution or artifact mutation."""

import copy
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ddagent.data.dora_compat import TASKS
from ddagent.data.io import read_json
from ddagent.data.task_identity import project_task_id, select_task_records, task_code
from ddagent.eval.dora_compat import MISSING_INPUT_NOTES, normalize_tool_name
from ddagent.ledger.handles import HandleRegistry
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.session import InputRecord, Session
from ddagent.schemas.submit import SubmitRecord
from ddagent.schemas.tool_contracts import GATEWAY_TOOLS


@dataclass
class Step:
    idx: int
    tool: str
    status: str
    executed_or_cached: bool
    args_raw: dict
    args_resolved: dict | None
    outputs: dict[str, str]
    values: dict
    raw_output: dict | None = None
    error: dict | None = None
    bindings: dict = field(default_factory=dict)

    def effective_args(self) -> dict:
        return {**self.args_raw, **(self.args_resolved or {}), **self.bindings}


def is_dora(step: Step) -> bool:
    name = step.tool.removeprefix("gateway.")
    return name.replace(".", "_") not in GATEWAY_TOOLS and step.tool not in {"tool.loop", "tool.reduce"}


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("JSONL records must be objects")
    return rows


@dataclass
class GatewayRun:
    session: Session
    calls: list[ToolCallRecord]
    registry: HandleRegistry
    submits: list[SubmitRecord]
    replay: dict
    fallback_provenance: dict | None = None


def read_gateway(session_dir: str | Path) -> GatewayRun:
    directory = Path(session_dir)
    session = Session.model_validate(read_json(directory / "session.json"))
    calls = [ToolCallRecord.model_validate(row) for row in read_jsonl(directory / "calls.jsonl")]
    if len({c.step_idx for c in calls}) != len(calls) or len({c.call_id for c in calls}) != len(calls):
        raise ValueError("duplicate call ID or step index")
    calls.sort(key=lambda c: c.step_idx)
    scope = (session.run_id, session.task_id, session.attempt_id)
    if any((c.scope.run_id, c.scope.task_id, c.scope.attempt_id) != scope or c.scope.session != session.session for c in calls):
        raise ValueError("call scope differs from session")
    inputs = [InputRecord.model_validate(row) for row in read_json(directory / "inputs.json")]
    ledgers = [[Artifact.model_validate(row) for row in read_json(directory / name)]
               for name in ("ledger.json", "artifacts.json") if (directory / name).exists()]
    if len(ledgers) == 2 and {a.handle: a for a in ledgers[0]} != {a.handle: a for a in ledgers[1]}:
        raise ValueError("committed ledger copies disagree")
    registry = HandleRegistry(inputs, {})
    registry.register(ledgers[0] if ledgers else [])
    submits = [SubmitRecord.model_validate(row) for row in read_jsonl(directory / "submits.jsonl")]
    if len({s.seq for s in submits}) != len(submits):
        raise ValueError("duplicate submit sequence")
    submits.sort(key=lambda s: s.seq)
    replay = read_json(directory / "replay_record.json") if (directory / "replay_record.json").exists() else {}
    from ddagent.eval.fallback_provenance import recorded_fallback_origin

    provenance = recorded_fallback_origin(directory, session, calls, submits, replay)
    return GatewayRun(session, calls, registry, submits, replay, provenance)


def gateway_steps(run: GatewayRun) -> list[Step]:
    result = []
    for call in run.calls:
        outputs = {a.output_key: a.path for a in run.registry.artifacts.values()
                   if call.status == "SUCCEEDED" and a.call_id == call.call_id and a.handle in call.outputs}
        raw = copy.deepcopy(call.raw_output)
        values = {key: value for key, value in (raw or {}).items() if key not in outputs}
        result.append(Step(call.step_idx, normalize_tool_name(call.tool), call.status,
            call.executed or call.metrics.cache_hit, copy.deepcopy(call.llm_raw_args),
            copy.deepcopy(call.resolved_args), outputs, values, raw,
            call.observation.get("error") or (call.error.model_dump(mode="json") if call.error else None),
            {binding.arg: copy.deepcopy(binding.bound_value) for binding in call.bindings}))
    return result


def steps_from_gateway(session_dir: str | Path) -> list[Step]:
    return gateway_steps(read_gateway(session_dir))


def dora_records(run_dir: str | Path, task_ids: Iterable[str] | None = None, *,
                 reject_extra: bool = True) -> dict[str, dict]:
    directory = Path(run_dir)
    files = [directory / "benchmark.jsonl"] if (directory / "benchmark.jsonl").is_file() else sorted(directory.glob("*/benchmark.jsonl"))
    result, native_ids = {}, []
    for path in files:
        for row in read_jsonl(path):
            qid = row.get("question_id")
            if not isinstance(qid, str):
                raise ValueError("missing or duplicate DORA question ID")
            code = task_code(row.get("task_category_code"))
            if path.parent.name in TASKS.values() and task_code(path.parent.name) != code:
                raise ValueError("DORA record category differs from source directory")
            sample, separator, index = qid.rpartition("_task")
            if not separator or not index.isascii() or not index.isdigit() or str(int(index)) != index:
                raise ValueError("invalid DORA question ID")
            key = project_task_id(code, sample, int(index))
            if key in result:
                raise ValueError("missing or duplicate DORA question ID")
            result[key] = row
            native_ids.append(qid)
    return select_task_records(result, native_ids if task_ids is None else task_ids,
                               require_all=False, reject_extra=reject_extra)


def dora_steps(record: dict) -> list[Step]:
    from ddagent.pipelines.rgold import steps_of, walk

    result = []
    for i, step in enumerate(steps_of(record.get("trajectory", []))):
        obs = step.obs
        failed = (not obs or obs.get("status") in {"stub", "failed", "error"} or "error" in obs or
                  any(note in str(obs.get("note", "")) for note in MISSING_INPUT_NOTES))
        outputs = {".".join(map(str, path)): value for path, value in walk(obs)
                   if path and isinstance(value, str) and looks_path(value)} if not failed else {}
        result.append(Step(i, step.tool, "FAILED" if failed else "SUCCEEDED", bool(obs),
            copy.deepcopy(step.args), copy.deepcopy(step.args), outputs,
            {k: v for k, v in obs.items() if k not in outputs}, copy.deepcopy(obs), obs if failed else None))
    return result


def looks_path(value: Any) -> bool:
    return isinstance(value, str) and (value.startswith(("@in.", "@s", "/", "./", "../")) or
        "\\" in value or ("/" in value and "." in value.rsplit("/", 1)[-1]) or
        value.lower().endswith((".tif", ".tiff", ".png", ".geojson", ".shp")))


def steps_from_dora_run(run_dir: str | Path, question_id: str) -> list[Step]:
    return dora_steps(dora_records(run_dir, [question_id], reject_extra=False)[question_id])
