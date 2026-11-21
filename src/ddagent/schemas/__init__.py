"""Versioned contracts, stable JSONL and deterministic Draft 2020-12 export."""

from pathlib import Path

from pydantic import BaseModel

from ddagent.hashing import canonical_json
from ddagent.schemas.calls import Observation, ToolCallRecord
from ddagent.schemas.errors import ErrorObject, GuardEvent
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.public_task import InputRef, PublicTask
from ddagent.schemas.replay import EnvSnapshot, ReplayRecord, RunIndexLine
from ddagent.schemas.session import InputRecord, Session
from ddagent.schemas.submit import SubmitRecord

__all__ = [
    "Artifact", "EnvSnapshot", "ErrorObject", "GuardEvent", "InputRecord", "InputRef",
    "Observation", "PublicTask", "ReplayRecord", "RunIndexLine", "Session", "SubmitRecord",
    "ToolCallRecord", "export_schemas", "to_json_line",
]

TOP_LEVEL_MODELS: tuple[type[BaseModel], ...] = (
    PublicTask, InputRef, Session, InputRecord, Artifact, GuardEvent, ErrorObject,
    ToolCallRecord, Observation, SubmitRecord, ReplayRecord, EnvSnapshot, RunIndexLine,
)


def to_json_line(model: BaseModel) -> str:
    """Return one canonical JSON object plus LF, suitable for appending to JSONL."""
    return canonical_json(model.model_dump(mode="json")) + "\n"


def export_schemas(directory: str | Path) -> list[Path]:
    """Export all 13 contracts; identical inputs always produce identical bytes."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    paths = []
    for model in sorted(TOP_LEVEL_MODELS, key=lambda item: item.__name__):
        schema = model.model_json_schema()
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        schema["$id"] = f"ddagent/{model.__name__}/1.0"
        path = target / f"{model.__name__}.schema.json"
        path.write_text(canonical_json(schema) + "\n", encoding="utf-8", newline="\n")
        paths.append(path)
    return paths
