"""Bounded dictionary-field syntax; it never denotes a file or executable code."""

import re

from ddagent.ids import looks_like_raw_path

FIELD = r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*"
TEMPLATE_TOKEN = re.compile(r"\{(" + FIELD + r")\}")


def valid_field(value: object, *, optional: bool = False) -> bool:
    return ((optional and value in (None, "")) or
            isinstance(value, str) and len(value) <= 256 and re.fullmatch(FIELD, value) is not None)


def valid_template(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or len(value) > 2048:
        return False
    literal = TEMPLATE_TOKEN.sub("", value)
    return "{" not in literal and "}" not in literal and not looks_like_raw_path(literal)
