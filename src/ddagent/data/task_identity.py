"""Pure project/native identity mapping; safe for runtime and evaluation alike.

Native DORA IDs are unique only within a TASKS source. New project IDs reserve
the t1__...t5__ prefixes. Legacy IDs may be read only when unambiguous; no saved
manifest, registration or run is rewritten by these helpers.
"""

from collections.abc import Iterable, Mapping
from typing import TypeVar

from ddagent.data.dora_compat import TASKS
from ddagent.ids import validate_task_id

T = TypeVar("T")


def task_code(value: str) -> str:
    """Resolve a fixed source stem or case-insensitive task code."""
    if not isinstance(value, str):
        raise ValueError("unknown task source")
    code = value.lower()
    if code in TASKS:
        return code
    matches = [key for key, stem in TASKS.items() if stem == value]
    if len(matches) != 1:
        raise ValueError("unknown task source")
    return matches[0]


def project_task_id(source: str, sample_id: str, index: int) -> str:
    """Construct a globally unique ID without altering the native sample ID."""
    if not isinstance(sample_id, str) or not sample_id or type(index) is not int or index < 0:
        raise ValueError("invalid native sample/index")
    return validate_task_id(f"{task_code(source)}__{sample_id}_task{index}")


def native_task_id(identifier: str, sample_id: str, source: str) -> str:
    """Validate against explicit public/source identity, then return native ID."""
    validate_task_id(identifier)
    suffix = identifier.rsplit("_task", 1)[1]
    if not suffix.isascii() or not suffix.isdigit() or str(int(suffix)) != suffix:
        raise ValueError("invalid task index")
    native = f"{sample_id}_task{suffix}"
    scoped = project_task_id(source, sample_id, int(suffix))
    if identifier not in {native, scoped}:
        raise ValueError("project/native task identity mismatch")
    return native


def select_task_records(records: Mapping[str, T], requested: Iterable[str], *,
                        require_all: bool = True, reject_extra: bool = False) -> dict[str, T]:
    """Map scoped records to requested IDs; ambiguous legacy aliases fail closed."""
    ids = list(requested)
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate requested task IDs")
    aliases: dict[str, list[str]] = {}
    for identifier in records:
        code, native = identifier.split("__", 1)
        task_code(code)
        validate_task_id(native)
        aliases.setdefault(native, []).append(identifier)
    selected, used = {}, set()
    for identifier in ids:
        validate_task_id(identifier)
        matches = [identifier] if identifier in records else aliases.get(identifier, [])
        if len(matches) > 1:
            raise ValueError("ambiguous legacy task ID; use a scoped project task ID")
        if not matches:
            if require_all:
                raise ValueError("requested task identity is missing")
            continue
        key = matches[0]
        if key in used:
            raise ValueError("task selected through both native and scoped IDs")
        selected[identifier] = records[key]
        used.add(key)
    if reject_extra and used != set(records):
        raise ValueError("unknown or unrequested task identity")
    return selected
