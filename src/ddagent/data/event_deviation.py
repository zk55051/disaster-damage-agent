"""Explicit approval of a source-bound event-count deviation; never infer events."""

import json
import re
from pathlib import Path

from ddagent.hashing import canonical_json, sha256_text

_FIELDS = {"version", "decision_ref", "approved_by", "reason", "source_tasks_sha256",
           "event_map_sha256", "expected_event_count", "observed_mapped_event_count",
           "qualifying_event_count", "unresolved_sample_ids"}
_SHA = re.compile(r"[0-9a-f]{64}\Z")


def validate_deviation_document(value: object) -> dict:
    """Reject implicit approvals, type coercion, unknown fields and non-finite JSON."""
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError("invalid event-count deviation fields")
    try:
        canonical_json(value)
    except (ValueError, TypeError):
        raise ValueError("event-count deviation must contain finite JSON") from None
    for name in ("decision_ref", "approved_by", "reason"):
        if not isinstance(value[name], str) or not value[name].strip():
            raise ValueError("event-count deviation requires a decision, approver and reason")
    for name in ("version", "expected_event_count", "observed_mapped_event_count", "qualifying_event_count"):
        if type(value[name]) is not int or value[name] < 1:
            raise ValueError("invalid event-count deviation integer")
    if value["version"] != 1 or value["expected_event_count"] != 45:
        raise ValueError("unsupported event-count deviation version or expected count")
    sources = value["source_tasks_sha256"]
    if (not isinstance(sources, dict) or not sources or
            any(not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not _SHA.fullmatch(v)
                for k, v in sources.items())):
        raise ValueError("invalid event-count deviation source hashes")
    if not isinstance(value["event_map_sha256"], str) or not _SHA.fullmatch(value["event_map_sha256"]):
        raise ValueError("invalid event-count deviation mapping hash")
    unresolved = value["unresolved_sample_ids"]
    if (not isinstance(unresolved, list) or
            any(not isinstance(s, str) or not s.strip() for s in unresolved) or
            len(unresolved) != len(set(unresolved))):
        raise ValueError("invalid or duplicate unresolved sample IDs")
    return value


def load_event_deviation(path: str | Path) -> dict:
    """Read an explicit approval file without permissive JSON constants."""
    def unique_object(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = item
        return result

    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"),
                           object_pairs_hook=unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-finite JSON")))
    except (json.JSONDecodeError, ValueError):
        raise ValueError("invalid event-count deviation JSON") from None
    return validate_deviation_document(value)


def event_map_hash(overrides: dict[str, str]) -> str:
    return sha256_text(canonical_json(overrides))


def audit_event_deviation(document: dict, rows: list[dict], sources: dict[str, str],
                          overrides: dict[str, str], *, sample_ids: set[str] | None = None) -> dict:
    """Verify all unknown samples are nonqualifying and all eligible events are mapped."""
    document = validate_deviation_document(document)
    if document["source_tasks_sha256"] != sources:
        raise ValueError("event-count deviation source hashes differ")
    if document["event_map_sha256"] != event_map_hash(overrides):
        raise ValueError("event-count deviation mapping hash differs")
    samples = sample_ids if sample_ids is not None else {r["sample_id"] for r in rows}
    missing = samples - overrides.keys()
    if set(document["unresolved_sample_ids"]) != missing:
        raise ValueError("event-count deviation unresolved set differs from unmapped samples")
    if any(type(r["qualifying"]) is not bool for r in rows):
        raise ValueError("invalid inventory qualifying flag")
    if any(r["qualifying"] and r["sample_id"] in missing for r in rows):
        raise ValueError("unresolved sample contains a qualifying question")
    for row in rows:
        expected = overrides.get(row["sample_id"])
        if row["sample_id"] not in missing and (not isinstance(expected, str) or not expected.strip()):
            raise ValueError("event-count deviation requires explicit valid event mappings")
        invalid = (row["event_id"] not in (None, "") if row["sample_id"] in missing
                   else row["event_id"] != expected)
        if invalid:
            raise ValueError("inventory event mapping differs from approved mapping")
    mapped_events = {overrides[s] for s in samples if s in overrides}
    qualifying_events = {r["event_id"] for r in rows if r["qualifying"]}
    if (len(mapped_events) != document["observed_mapped_event_count"] or
            len(qualifying_events) != document["qualifying_event_count"]):
        raise ValueError("event-count deviation observed counts differ")
    return {"document": document, "document_sha256": sha256_text(canonical_json(document)),
            "verified": True, "unresolved_samples": sorted(missing),
            "unresolved_qualifying_questions": 0, "qualifying_samples_explicitly_mapped": True,
            "mapped_event_count": len(mapped_events), "qualifying_event_count": len(qualifying_events)}


def recorded_deviation(value: object) -> dict | None:
    """Extract and integrity-check a persisted approval before rebuilding a split."""
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("verified") is not True:
        raise ValueError("invalid recorded event-count deviation")
    document = validate_deviation_document(value.get("document"))
    if value.get("document_sha256") != sha256_text(canonical_json(document)):
        raise ValueError("recorded event-count deviation hash differs")
    return document
