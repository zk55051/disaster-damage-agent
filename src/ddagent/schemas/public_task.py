"""Public manifest contracts (02 §3)."""

from typing import Any, Literal

from ddagent.schemas.common import InputHandleStr, Record, Role, Sha256, TaskId


class InputRef(Record):
    keypath: list[str | int]
    rel_path: str
    role: Role


class PublicTask(Record):
    task_id: TaskId
    sample_id: str
    event_id: str
    split: Literal["dev", "test"]
    task_category: str
    task_category_code: str
    question: str
    answer_fields: dict[str, str]
    answer_format: dict[str, str]
    metadata: dict[str, Any]
    input_handles: dict[InputHandleStr, InputRef]
    source_sha256: Sha256
