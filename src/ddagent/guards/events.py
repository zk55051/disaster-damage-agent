"""Guard events and scenario-specific errors, using only 02 §7 defaults."""

from typing import Any

from ddagent.schemas.errors import ERROR_CODES, ErrorObject, GuardEvent, make_error


def guard_event(check: str, code: str, action: str, message: str, *,
                enforced: bool = True, source: str | None = None,
                detail: dict[str, Any] | None = None) -> GuardEvent:
    spec = ERROR_CODES[code]
    source = source or spec.default_source
    if source not in spec.sources:
        raise ValueError(f"{code} needs a scenario-specific source")
    guard = ("scope" if check == "S0" else "pre" if check.startswith("P") else
             "post" if check.startswith("Q") else "answer")
    return GuardEvent(guard=guard, check=check, code=code, action=action,
                      enforced=enforced, source=source, message=message, detail=detail or {})


def rejection_error(event: GuardEvent) -> ErrorObject:
    """GuardEvent has no retryable field; preserve the frozen model."""
    kwargs = {"source": event.source}
    if event.code == "E-04":
        kwargs["retryable"] = event.check == "P7"
    return make_error(event.code, event.message, **kwargs)
