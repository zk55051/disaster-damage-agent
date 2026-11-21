"""UTC ISO 8601 timestamp helpers (02 §1)."""

from datetime import UTC, datetime


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    """Parse an aware ISO 8601 timestamp and normalize it to UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("ISO 8601 timestamp must include a timezone")
    return parsed.astimezone(UTC)
