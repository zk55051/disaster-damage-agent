"""Successful, durable calls are the only source of idempotent observations."""

from ddagent.hashing import canonical_json, sha256_text


def idempotency_key(session: str, tool: str, resolved_args: dict) -> str:
    return sha256_text(canonical_json({"session": session, "tool": tool, "resolved_args": resolved_args}))


def lookup(calls: list, key: str):
    """Uses SessionStore's recovered calls directly; rejected/failed calls never enter."""
    return next((c for c in calls if c.status == "SUCCEEDED" and c.idempotency_key == key), None)
