"""Durable answer submission shared by MCP and admin fallback."""

import copy
from typing import TYPE_CHECKING

from ddagent.gateway import answer_transactions, evidence
from ddagent.gateway.fallback_provenance import derive_last_submit
from ddagent.guards.answer import AnswerCheck, AnswerLedger, check_answer, decide_answer, rewritten_answer
from ddagent.hashing import canonical_json
from ddagent.ledger import store as disk
from ddagent.ledger.handles import HandleRegistry
from ddagent.schemas.calls import CallMetrics, ToolCallRecord
from ddagent.schemas.session import Session, StateTransition
from ddagent.schemas.submit import SubmitRecord
from ddagent.timeutil import utc_now_iso

if TYPE_CHECKING:
    from ddagent.gateway.sessions import SessionStore


def submit(store: "SessionStore", session: Session, answer: dict, refs: dict | None, *, submitted_by: str = "agent",
           step: int | None = None, started: str | None = None, raw_text: str = "",
           fallback_provenance: dict | None = None) -> tuple[SubmitRecord, dict]:
    token, directory = session.session, store.directory(session)
    previous = store.submits[token]
    if any(s.verdict != "rejected" and s.submitted_by == "agent" for s in previous):
        raise ValueError("an agent answer has already been accepted")
    if session.state != "open":
        raise ValueError("session is not open")
    if fallback_provenance is not None:
        if submitted_by != "fallback":
            raise ValueError("fallback provenance requires the fallback channel")
        selected = derive_last_submit(session, store.calls[token], previous, fallback_provenance.get("source_call_id"))
        if (canonical_json(selected.provenance) != canonical_json(fallback_provenance) or
                canonical_json(selected.answer) != canonical_json(answer) or
                canonical_json(selected.evidence) != canonical_json(refs)):
            raise ValueError("fallback provenance does not match the complete source objects")
    task = store.task(session)
    mode = getattr(store.gateway.profiles, session.profile).answer
    if submitted_by == "fallback" and mode != "off":
        mode = "shadow"
    ledger = AnswerLedger(HandleRegistry(store.inputs[token], store.artifacts[token]), store.contracts.tools,
                          evidence.scope_of(session), task.metadata)
    checked = check_answer(answer, refs, task.answer_fields, ledger, store.calls[token]) if mode != "off" else AnswerCheck()
    verdict, retries = decide_answer(checked, session.answer_retries_left, mode)
    if submitted_by == "fallback" and (checked.violations or fallback_provenance is not None):
        verdict = "accepted_unverified"
    enforced = mode == "enforce"
    events = checked.events if enforced else []
    shadow = [] if enforced else [e.model_copy(update={"enforced": False}) for e in checked.events]
    final_answer = rewritten_answer(answer, checked.rewrites) if enforced else copy.deepcopy(answer)
    receipt = SubmitRecord(seq=len(previous), at=utc_now_iso(), submitted_by=submitted_by,
        answer=final_answer, evidence=refs, verdict=verdict, events=events, shadow_events=shadow,
        rewritten=checked.rewrites if enforced else {}, retries_left_after=retries, evidence_url=None)
    before = session.model_copy(deep=True)
    marker = answer_transactions.begin(directory, before)
    call = None
    try:
        if verdict != "rejected":
            builder = evidence.build
            if store.gateway.product:
                from ddagent.product.report import build as builder
            receipt.evidence_url = builder(store, session, task, receipt,
                store.environment.get_for_session(directory, store.project_root),
                **({"fallback_provenance": fallback_provenance} if fallback_provenance is not None else {}))
        result = {"verdict": verdict, "feedback": [e.message for e in checked.violations] if enforced else [],
                  "retries_left": retries, "evidence_url": receipt.evidence_url}
        observation = {"schema_version": "1.0", "status": "ok", "tool": "task_submit_answer",
                       "step": step, "result": result, "artifacts": [],
                       "notes": [e.model_dump(mode="json") for e in events if e.action != "reject"]}
        if step is not None:
            call = ToolCallRecord(call_id=f"c-{step:04d}", step_idx=step, scope=evidence.scope_of(session),
                group=session.group, profile=session.profile, tool_alias="task_submit_answer",
                tool="gateway.task_submit_answer", llm_raw_args={"answer": answer, "evidence": refs},
                resolved_args=None, bindings=[], status="SUCCEEDED", executed=False, idempotent_of=None,
                error=None, guard_events=events, shadow_events=shadow, raw_output=result, outputs=[],
                observation=observation, metrics=CallMetrics(started_at=started, ended_at=utc_now_iso(),
                    runtime_s=0., lock_wait_s=0., cold_start=False, peak_vram_mb=None, vram_baseline_mb=None,
                    peak_rss_mb=None, cache_hit=False), cache_key=None, idempotency_key=None)
        disk.append_jsonl(disk.child(directory, "submits.jsonl"), receipt.model_dump(mode="json", by_alias=True))
        if call:
            disk.append_jsonl(disk.child(directory, "calls.jsonl"), call.model_dump(mode="json"))
        if submitted_by == "fallback":
            disk.write_json(disk.child(directory, "fallback.json"),
                            {"raw_text": store.redact(raw_text), **(fallback_provenance or {})})
        session.answer_retries_left = retries
        if verdict != "rejected":
            session.state, session.submitted_by = "submitted", submitted_by
            session.state_history.append(StateTransition(state="submitted", at=receipt.at, reason=verdict))
        store.persist(session)
        marker.unlink()
    except BaseException as exc:
        session.__dict__.update(before.__dict__)
        try:
            answer_transactions.recover(directory)
        except (OSError, ValueError, KeyError, TypeError):
            session.state = "infra_aborted"
            session.state_history.append(StateTransition(state="infra_aborted", at=utc_now_iso(),
                                                         reason="unfinished answer transaction"))
        if isinstance(exc, Exception):
            raise OSError("answer transaction could not be persisted") from exc
        raise
    previous.append(receipt)
    if call:
        store.calls[token].append(call)
    return receipt, observation
