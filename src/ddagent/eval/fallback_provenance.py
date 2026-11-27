"""Validate the optional, server-authoritative last-submit fallback origin."""

from pathlib import Path

from ddagent.data.io import read_json
from ddagent.hashing import canonical_json
from ddagent.ledger.store import child
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.session import Session
from ddagent.schemas.submit import SubmitRecord

FIELDS = {"strategy", "source_call_id", "source_submit_seq", "answer_sha256", "evidence_sha256", "forced_unverified"}
STRATEGY = "fallback_from_last_submit"


def recorded_fallback_origin(directory: Path, session: Session, calls: list[ToolCallRecord],
                             submits: list[SubmitRecord], replay: dict) -> dict | None:
    """Bind provenance to whole durable objects, never to a Runner assertion."""
    fallback_path = child(directory, "fallback.json")
    bundle_path = child(directory, "evidence", "bundle.json")
    mirror_path = child(directory, "runner", "fallback_selection.json")
    fallback = read_json(fallback_path) if fallback_path.exists() else {}
    bundle = read_json(bundle_path) if bundle_path.exists() else {}
    mirror = read_json(mirror_path) if mirror_path.exists() else None
    if (not isinstance(fallback, dict) or not isinstance(bundle, dict) or
            mirror is not None and not isinstance(mirror, dict)):
        raise ValueError("invalid fallback provenance document")
    marked = fallback.get("strategy") is not None or bundle.get("fallback_provenance") is not None or mirror is not None
    if not marked:
        return None  # Preserve legacy conversion identity and output bytes.
    if fallback.get("strategy") != STRATEGY or not FIELDS.issubset(fallback):
        raise ValueError("last-submit fallback source is missing or invalid")
    from ddagent.gateway.fallback_provenance import derive_last_submit

    selection = derive_last_submit(session, calls, submits, fallback["source_call_id"])
    answer, evidence, expected = selection.answer, selection.evidence, selection.provenance
    observed = {key: fallback[key] for key in FIELDS}
    if canonical_json(observed) != canonical_json(expected):
        raise ValueError("fallback source metadata differs from durable submission")
    if not submits:
        raise ValueError("fallback has no durable final receipt")
    final = submits[-1]
    if (final.submitted_by != "fallback" or final.verdict != "accepted_unverified" or
            canonical_json(final.answer) != canonical_json(answer) or canonical_json(final.evidence) != canonical_json(evidence)):
        raise ValueError("fallback final answer differs from its whole source object")
    if canonical_json(bundle.get("fallback_provenance")) != canonical_json(expected):
        raise ValueError("evidence bundle fallback source differs")
    if (canonical_json(bundle.get("answer")) != canonical_json(answer) or
            canonical_json(bundle.get("evidence")) != canonical_json(evidence) or
            bundle.get("verdict") != "accepted_unverified"):
        raise ValueError("evidence bundle fallback objects differ from their source")
    if mirror is not None and canonical_json(mirror) != canonical_json(expected):
        raise ValueError("Runner fallback mirror differs from authoritative source")
    if replay:
        recorded = replay.get("final") or {}
        if (recorded.get("submitted_by") != "fallback" or recorded.get("verdict") != "accepted_unverified" or
                canonical_json(recorded.get("answer")) != canonical_json(answer) or
                canonical_json(recorded.get("evidence")) != canonical_json(evidence)):
            raise ValueError("replay fallback differs from the durable source")
    return expected
