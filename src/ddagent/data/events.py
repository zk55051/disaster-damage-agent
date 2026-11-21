"""Event identity from 05 §2; irregular identifiers require explicit overrides."""

import re
from collections.abc import Mapping


def event_id_from_sample(sample_id: str, overrides: Mapping[str, str] | None = None) -> str:
    if overrides and sample_id in overrides:
        event = overrides[sample_id]
        if not isinstance(event, str) or not event.strip():
            raise ValueError("event override must be a nonempty string")
        return event
    match = re.fullmatch(r"(.+)_\d+", sample_id)
    if match is None:
        raise ValueError("sample_id requires an explicit event override")
    return match[1]
