"""Build the frozen ReplayRecord from durable session receipts."""

from typing import TYPE_CHECKING

from ddagent.gateway.evidence import scope_of
from ddagent.schemas.replay import ReplayRecord
from ddagent.schemas.session import Session
from ddagent.timeutil import parse_iso

if TYPE_CHECKING:
    from ddagent.gateway.sessions import SessionStore


def build(store: "SessionStore", session: Session, reason: str) -> ReplayRecord:
    token = session.session
    calls = store.calls[token]
    accepted = next((s for s in reversed(store.submits[token]) if s.verdict != "rejected"), None)
    # An unfinished output transaction invalidates a prior accepted conclusion.
    final = None
    if accepted and session.state != "infra_aborted":
        paths = {a.handle: a.path for a in store.artifacts[token].values()}
        def resolve(value):
            if isinstance(value, dict):
                return {k: resolve(v) for k, v in value.items()}
            if isinstance(value, list):
                return [resolve(v) for v in value]
            return paths.get(value, value) if isinstance(value, str) else value
        final = {"answer": accepted.answer, "evidence": accepted.evidence, "verdict": accepted.verdict,
                 "submitted_by": accepted.submitted_by, "answer_resolved": resolve(accepted.answer)}
    events = [e for c in calls for e in c.guard_events]
    shadow = [e for c in calls for e in c.shadow_events]
    for submission in store.submits[token]:
        if submission.submitted_by == "fallback":
            events.extend(submission.events)
            shadow.extend(submission.shadow_events)
    ended = session.state_history[-1].at
    def peak(name):
        values = [getattr(c.metrics, name) for c in calls if getattr(c.metrics, name) is not None]
        return max(values) if values else None
    return ReplayRecord(scope=scope_of(session), group=session.group, profile=session.profile,
        client=session.client, state=session.state, close_reason=reason,
        public_task_sha256=session.public_task_sha256, calls=[c.call_id for c in calls], final=final,
        counts={"calls": len(calls), "rejected": sum(c.status == "REJECTED" for c in calls),
                "failed": sum(c.status == "FAILED" for c in calls),
                "replayed": sum(c.status == "REPLAYED" for c in calls),
                "cache_hits": sum(c.metrics.cache_hit for c in calls),
                "rewrites": sum(e.action == "rewrite" for e in events),
                "shadow_violations": sum(e.action in {"reject", "rewrite"} for e in shadow)},
        timing={"created_at": session.created_at, "closed_at": ended,
                "wall_s": max(0., (parse_iso(ended) - parse_iso(session.created_at)).total_seconds()),
                "tool_s": sum(c.metrics.runtime_s for c in calls),
                "lock_wait_s": sum(c.metrics.lock_wait_s for c in calls)},
        resources={"peak_vram_mb": peak("peak_vram_mb"), "peak_rss_mb": peak("peak_rss_mb")},
        llm=store.usage[token], env=store.environment.get_for_session(store.directory(session), store.project_root),
        replay_levels={"L1": True, "L2": "not_run", "L3": "not_run"})
