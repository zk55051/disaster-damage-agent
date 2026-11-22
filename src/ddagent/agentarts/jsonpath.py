"""A small JSON-only path grammar; no expressions, attributes or evaluation."""

import re
from typing import Any

_PART = re.compile(r"\.([\w-]+)|\[(-?(?:0|[1-9][0-9]*))\]", re.UNICODE)


def parse_path(path: str) -> tuple[str | int, ...]:
    """Accept $, dotted object keys and signed list indices; reject other syntax."""
    if not isinstance(path, str) or not path.startswith("$"):
        raise ValueError("invalid JSON path")
    parts = []
    position = 1
    while position < len(path):
        match = _PART.match(path, position)
        if match is None:
            raise ValueError("invalid JSON path")
        key, index = match.groups()
        parts.append(key if key is not None else int(index))
        position = match.end()
    return tuple(parts)


def get_path(value: Any, path: str) -> Any:
    """Return None on absent keys, wrong container types and out-of-range indices."""
    for part in parse_path(path):
        if isinstance(part, str):
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
        else:
            if not isinstance(value, list) or not -len(value) <= part < len(value):
                return None
            value = value[part]
    return value
