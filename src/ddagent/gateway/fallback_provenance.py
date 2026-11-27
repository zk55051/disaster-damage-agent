"""Whole-object fallback provenance derived only from committed session records."""

import copy
from dataclasses import dataclass

from ddagent.guards.answer import rewritten_answer
from ddagent.hashing import canonical_json, sha256_text
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.common import Scope
from ddagent.schemas.session import Session
from ddagent.schemas.submit import SubmitRecord

LAST_SUBMIT = "fallback_from_last_submit"


@dataclass(frozen=True)
class FallbackSelection:
    answer: dict
    evidence: dict | None
    provenance: dict


def object_sha256(value: object) -> str:
    """Bind an entire JSON object, preserving numeric and boolean types."""
    return sha256_text(canonical_json(value))


def derive_last_submit(session: Session, calls: list[ToolCallRecord], submits: list[SubmitRecord],
                       source_call_id: str) -> FallbackSelection:
    """Select the last durable Agent object, never the best or a fieldwise merge.

    The caller holds the session lock for a live submission. This pure function
    also validates saved provenance on the isolated evaluation side.
    """
    agents = [receipt for receipt in submits if receipt.submitted_by == "agent"]
    if not agents or any(receipt.verdict != "rejected" for receipt in agents):
        raise ValueError("last-submit fallback requires an unaccepted Agent submission")
    if len({receipt.seq for receipt in submits}) != len(submits):
        raise ValueError("duplicate submission sequence")
    agents.sort(key=lambda receipt: receipt.seq)
    scope = Scope(**{key: getattr(session, key) for key in Scope.model_fields})
    sources = sorted((call for call in calls if call.tool == "gateway.task_submit_answer" and
                      call.status == "SUCCEEDED" and call.scope == scope and
                      call.observation.get("status") == "ok" and
                      (call.observation.get("result") or {}).get("verdict") in
                      {"accepted", "accepted_unverified", "rejected"}), key=lambda call: call.step_idx)
    if len(sources) != len(agents) or len({call.call_id for call in sources}) != len(sources):
        raise ValueError("submission call and receipt history differ")
    for call, receipt in zip(sources, agents, strict=True):
        args = call.llm_raw_args
        if (call.call_id != f"c-{call.step_idx:04d}" or not isinstance(args.get("answer"), dict) or
                not isinstance(args.get("evidence"), dict) or
                (call.observation.get("result") or {}).get("verdict") != receipt.verdict or
                (call.raw_output or {}).get("verdict") != receipt.verdict or
                canonical_json(args["evidence"]) != canonical_json(receipt.evidence)):
            raise ValueError("submission source does not match its receipt")
        rewrites = {name: change.model_dump(mode="json", by_alias=True) for name, change in receipt.rewritten.items()}
        if canonical_json(rewritten_answer(args["answer"], rewrites)) != canonical_json(receipt.answer):
            raise ValueError("submission answer does not match its receipt")
    source, receipt = sources[-1], agents[-1]
    if source.call_id != source_call_id:
        raise ValueError("source must be the last durable Agent submission in this session")
    answer, evidence = copy.deepcopy(source.llm_raw_args["answer"]), copy.deepcopy(source.llm_raw_args["evidence"])
    provenance = {"strategy": LAST_SUBMIT, "source_call_id": source.call_id, "source_submit_seq": receipt.seq,
                  "answer_sha256": object_sha256(answer), "evidence_sha256": object_sha256(evidence),
                  "forced_unverified": True}
    return FallbackSelection(answer, evidence, provenance)
