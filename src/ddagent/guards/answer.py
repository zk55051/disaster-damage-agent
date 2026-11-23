"""Pure A1–A3 rules shared by submission and offline evidence evaluation."""

import copy
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ddagent.guards.scalars import VALUE_REF, scalar_source
from ddagent.ledger.handles import HandleRegistry
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.common import Scope
from ddagent.schemas.errors import GuardEvent
from ddagent.schemas.tool_contracts import ToolContract

NUMERIC = {"scalar_count", "scalar_continuous", "scalar_numeric", "ratio_pct", "scalar_dict"}
REF = re.compile(r"@s([0-9]+)\.([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)\Z")


def is_number(value: Any) -> bool:
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True)
class AnswerLedger:
    registry: HandleRegistry
    tools: dict[str, ToolContract]
    scope: Scope
    public_metadata: dict = field(default_factory=dict)


@dataclass
class AnswerCheck:
    violations: list[GuardEvent] = field(default_factory=list)
    rewrites: dict[str, dict] = field(default_factory=dict)
    events: list[GuardEvent] = field(default_factory=list)


def resolve_value(ref: Any, calls: list[ToolCallRecord], scope: Scope) -> tuple[Any, ToolCallRecord]:
    match = REF.fullmatch(ref) if isinstance(ref, str) else None
    if not match:
        raise ValueError("use a value_ref such as @s2.area_m2")
    call = next((c for c in calls if c.step_idx == int(match[1]) and
                 c.scope == scope and c.status == "SUCCEEDED"), None)
    if call is None:
        raise ValueError("reference must name a SUCCEEDED call in this session")
    value = call.raw_output
    try:
        for key in match[2].split("."):
            value = value[int(key)] if isinstance(value, list) else value[key]
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("reference is missing from raw_output") from None
    return value, call


def effective_args(call: ToolCallRecord) -> dict:
    # Cached SUCCEEDED calls intentionally have no resolved_args. Original
    # handles and recorded bindings retain provenance without claiming execution.
    result = {**call.llm_raw_args, **(call.resolved_args or {})}
    for binding in call.bindings:
        result[binding.arg] = binding.bound_value
    return result


def stat_sources(value: Any, before_step: int, ledger: AnswerLedger,
                 calls: list[ToolCallRecord]) -> list[ToolCallRecord]:
    if not is_number(value):
        return []
    return [c for c in calls if c.scope == ledger.scope and c.status == "SUCCEEDED" and
            c.step_idx < before_step and ledger.tools.get(c.tool) is not None and
            ledger.tools[c.tool].category == "stat" and
            any(is_number((c.raw_output or {}).get(key)) and c.raw_output[key] == value
                for key in ledger.tools[c.tool].value_outputs) and has_required_chain(c, ledger, calls)]


def has_required_chain(call: ToolCallRecord, ledger: AnswerLedger, calls: list[ToolCallRecord]) -> bool:
    # A scalar DAG may reference one predecessor from both operands repeatedly.
    # Cache only within this check, never across submissions or sessions.
    memo: dict[str, bool] = {}

    def visit(current: ToolCallRecord) -> bool:
        if current.call_id not in memo:
            memo[current.call_id] = False
            memo[current.call_id] = _required_chain(current, ledger, calls, visit)
        return memo[current.call_id]

    return visit(call)


def _required_chain(call: ToolCallRecord, ledger: AnswerLedger, calls: list[ToolCallRecord],
                    visit: Callable[[ToolCallRecord], bool]) -> bool:
    scoped = {c.call_id: c for c in calls if c.status == "SUCCEEDED" and c.scope == ledger.scope}

    def trace(current: ToolCallRecord, active: frozenset[str]) -> tuple[bool, bool, bool]:
        if current.call_id in active or current.call_id not in scoped:
            return False, False, False
        active = active | {current.call_id}
        tool = ledger.tools.get(current.tool)
        if tool is None:
            return False, False, False
        args = effective_args(current)
        for name, param in tool.params.items():
            if param.kind == "classes":
                selected = args.get(name)
                if not isinstance(selected, list) or not selected or any(type(v) is not int for v in selected):
                    return False, False, False
        damage, vector = False, False
        handles = {current.llm_raw_args.get(name) for name, param in tool.params.items()
                   if param.kind in {"image_in", "raster_in", "vector_in"} and
                   isinstance(current.llm_raw_args.get(name), str)}
        for artifact in ledger.registry.artifacts.values():
            if artifact.call_id == current.call_id:
                handles.update(edge.handle for edge in artifact.inputs)
        for handle in sorted(handles):
            try:
                receipt = ledger.registry.get(handle)
            except ValueError:
                return False, False, False
            if handle.startswith("@in."):
                vector |= receipt.role == "vector_layer"
                continue
            producer = scoped.get(receipt.call_id)
            expected_key = f"{ledger.scope.run_id}/{ledger.scope.task_id}/{ledger.scope.attempt_id}/{handle}"
            if (producer is None or handle not in producer.outputs or receipt.key != expected_key or
                    producer.step_idx >= current.step_idx):
                return False, False, False
            ok, upstream_damage, upstream_vector = trace(producer, active)
            if not ok:
                return False, False, False
            damage |= upstream_damage or (receipt.kind == "raster_mask" and
                                          ledger.tools[producer.tool].category == "perception")
            vector |= upstream_vector
        return True, damage, vector

    tool = ledger.tools.get(call.tool)
    if tool is None:
        return False
    if tool.scalar_flow is not None:
        if call.call_id not in scoped:
            return False
        for name, role in tool.scalar_flow.inputs.items():
            expression = call.llm_raw_args.get(name)
            if not isinstance(expression, str):
                return False
            try:
                value, origin = scalar_source(expression, role, ledger.tools, calls, ledger.scope,
                                              call.step_idx, ledger.public_metadata)
            except ValueError:
                return False
            bindings = [b for b in call.bindings if b.arg == name]
            if (len(bindings) != 1 or bindings[0].source != expression or bindings[0].llm_value != expression
                    or not is_number(bindings[0].bound_value) or bindings[0].bound_value != value
                    or call.resolved_args is None or not is_number(call.resolved_args.get(name))
                    or call.resolved_args[name] != value):
                return False
            if origin is not None:
                if not visit(origin):
                    return False
            elif role in {"depth_m", "capacity_m3"} and value <= 0:
                return False
        return True
    if call.tool == "calc.div":
        args = effective_args(call)
        for name in ("a", "b"):
            value = args.get(name)
            if isinstance(value, str):
                try:
                    value, origin = resolve_value(value, calls, ledger.scope)
                except ValueError:
                    return False
                if origin.step_idx >= call.step_idx or not is_number(value) or not visit(origin):
                    return False
            elif is_number(value):
                if not stat_sources(value, call.step_idx, ledger, calls):
                    return False
            else:
                return False
        return True
    ok, damage, vector = trace(call, frozenset())
    if tool.category == "stat":
        return ok and damage
    if tool.category in {"vector_op", "poi"}:
        return ok and damage and vector
    return False


def has_answer_chain(ref: str, origin: ToolCallRecord, ledger: AnswerLedger, calls: list[ToolCallRecord]) -> bool:
    tool = ledger.tools.get(origin.tool)
    if tool and tool.scalar_flow:
        match = VALUE_REF.fullmatch(ref)
        if match is None or match[2] not in tool.scalar_flow.outputs:
            return False
    return has_required_chain(origin, ledger, calls)


def check_answer(answer: dict, evidence: dict | None, answer_fields: dict[str, str],
                 ledger: AnswerLedger, calls: list[ToolCallRecord]) -> AnswerCheck:
    result = AnswerCheck()
    evidence = evidence or {}

    def issue(check: str, name: str, message: str, *, rewrite: bool = False, detail: dict | None = None):
        event = GuardEvent(guard="answer", check=check, code="E-12" if check == "A1" else "E-17",
                           action="rewrite" if rewrite else "reject", enforced=True, source="model",
                           message=f"{name}: {message}", detail={"field": name, **(detail or {})})
        result.events.append(event)
        if not rewrite:
            result.violations.append(event)

    def scalar(value: Any, ref: Any, kind: str, name: str, missing: bool = False):
        if value is None and not missing:
            if not (isinstance(ref, str) and ref.startswith("reason:") and ref[7:].strip()):
                issue("A1", name, "null requires reason:<explanation>; supply a reason or compute the value")
            return
        if missing or not is_number(value) or (kind == "scalar_count" and (value < 0 or int(value) != value)):
            issue("A1", name, "supply a finite numeric value of the declared type")
            return
        try:
            truth, origin = resolve_value(ref, calls, ledger.scope)
        except ValueError as exc:
            issue("A1", name, str(exc))
            return
        if not is_number(truth) or (kind == "scalar_count" and (truth < 0 or int(truth) != truth)):
            issue("A1", name, "reference must resolve to a finite number of the declared type")
            return
        equal = value == truth if kind == "scalar_count" else abs(value - truth) <= (
            1e-9 if abs(truth) < 1e-9 else .001 * abs(truth))
        if not equal:
            change = {"from": copy.deepcopy(value), "to": truth, "ref": ref}
            result.rewrites[name] = change
            issue("A1", name, "value rewritten to the supporting receipt", rewrite=True, detail=change)
        if not has_answer_chain(ref, origin, ledger, calls):
            issue("A2", name, "required perception/classes or damage/facility chain is missing; compute it first")

    for name, kind in answer_fields.items():
        if kind not in NUMERIC:
            continue
        value, ref = answer.get(name), evidence.get(name)
        if kind == "scalar_dict" and value is not None:
            if not isinstance(value, dict):
                issue("A1", name, "supply a dict with evidence for each key")
                continue
            for key in sorted(value):
                scalar(value[key], ref.get(key) if isinstance(ref, dict) else None,
                       "scalar_numeric", f"{name}.{key}")
        else:
            scalar(value, ref, kind, name, name not in answer)
    return result


def decide_answer(check: AnswerCheck, retries_left: int, mode: str = "enforce") -> tuple[str, int]:
    """A3 is pure; shadow never consumes retries or applies rewrites."""
    if mode != "enforce" or not check.violations:
        return "accepted", retries_left
    if retries_left > 0:
        return "rejected", retries_left - 1
    return "accepted_unverified", 0


def rewritten_answer(answer: dict, changes: dict[str, dict]) -> dict:
    result = copy.deepcopy(answer)
    for name, change in changes.items():
        if name in result:
            result[name] = change["to"]
        else:
            root, key = name.split(".", 1)
            result[root][key] = change["to"]
    return result
