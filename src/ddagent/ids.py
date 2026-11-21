"""Identifiers and handle syntax from 02 §2; no filesystem access."""

import re
import secrets
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

RUN_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
TASK_ID_PATTERN = r"[^\r\n]+_task[0-9]+"
ATTEMPT_ID_PATTERN = r"a[1-9][0-9]*"
SESSION_PATTERN = r"s-[0-9a-f]{16}"
CALL_ID_PATTERN = r"c-[0-9]{4,}"
SEG_PATTERN = r"[A-Za-z0-9_-]+"
INPUT_HANDLE_PATTERN = rf"@in\.{SEG_PATTERN}(?:\.{SEG_PATTERN})*"
OUTPUT_HANDLE_PATTERN = rf"@s[0-9]+\.{SEG_PATTERN}"
VALUE_REF_PATTERN = rf"@s[0-9]+\.{SEG_PATTERN}(?:\.{SEG_PATTERN})*"


class HandleError(ValueError):
    """A malformed handle or reference (the exception message explains why)."""


@dataclass(frozen=True)
class InputHandle:
    keypath: tuple[str, ...]


@dataclass(frozen=True)
class OutputHandle:
    step: int
    key: str


@dataclass(frozen=True)
class ValueRef:
    step: int
    keypath: tuple[str, ...]


def _validate(value: str, pattern: str, name: str) -> str:
    if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
        raise ValueError(f"invalid {name}: expected {pattern}")
    return value


def validate_run_id(value: str) -> str:
    return _validate(value, RUN_ID_PATTERN, "run_id")


def validate_task_id(value: str) -> str:
    return _validate(value, TASK_ID_PATTERN, "task_id (<sample_id>_task<i>)")


def validate_attempt_id(value: str) -> str:
    return _validate(value, ATTEMPT_ID_PATTERN, "attempt_id")


def new_session_token() -> str:
    return "s-" + secrets.token_hex(8)


def _step(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("step_idx must be a non-negative integer")
    return value


def call_id(step_idx: int) -> str:
    return f"c-{_step(step_idx):04d}"


def session_dir_id(run_id: str, task_id: str, attempt_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", f"{run_id}__{task_id}__{attempt_id}")


def next_attempt_id(existing: Iterable[str]) -> str:
    return f"a{max((int(validate_attempt_id(item)[1:]) for item in existing), default=0) + 1}"


def parse_handle(s: str) -> InputHandle | OutputHandle:
    if isinstance(s, str):
        if re.fullmatch(INPUT_HANDLE_PATTERN, s):
            return InputHandle(tuple(s[4:].split(".")))
        if re.fullmatch(OUTPUT_HANDLE_PATTERN, s):
            step, key = s[2:].split(".")
            return OutputHandle(int(step), key)
    raise HandleError("expected @in.<keypath> or @s<non-negative step>.<single output key>")


def format_input_handle(keypath: str | Sequence[str | int]) -> str:
    if isinstance(keypath, str):
        path = keypath
    else:
        if any(
            type(seg) not in (str, int)
            or (type(seg) is int and seg < 0)
            or re.fullmatch(SEG_PATTERN, str(seg)) is None
            for seg in keypath
        ):
            raise HandleError("keypath segments must match [A-Za-z0-9_-]+; indices must be non-negative")
        path = ".".join(str(seg) for seg in keypath)
    result = "@in." + path
    parse_handle(result)
    return result


def format_output_handle(step: int, key: str) -> str:
    try:
        _step(step)
    except ValueError as exc:
        raise HandleError(str(exc)) from exc
    if not isinstance(key, str):
        raise HandleError("output key must be a string")
    result = f"@s{step}.{key}"
    parse_handle(result)
    return result


def parse_value_ref(s: str) -> ValueRef:
    if not isinstance(s, str) or re.fullmatch(VALUE_REF_PATTERN, s) is None:
        raise HandleError("expected @s<non-negative step>.<value keypath>")
    step, *segments = s[2:].split(".")
    return ValueRef(int(step), tuple(segments))


def is_reason_ref(s: str) -> bool:
    return isinstance(s, str) and s.startswith("reason:") and bool(s[7:].strip())


def looks_like_raw_path(s: str) -> bool:
    """Apply the literal S0 heuristic, including its broad 'http' prefix."""
    return isinstance(s, str) and not s.startswith("@") and bool(
        "/" in s
        or "\\" in s
        or re.search(r"\.\w{1,6}$", s)
        or re.match(r"^[A-Za-z]:", s)
        or s.startswith(("~", ".", "http"))
    )
