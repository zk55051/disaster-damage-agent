"""Shared fixed structures and scalar validation (02 §1–§2)."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from ddagent.ids import (
    ATTEMPT_ID_PATTERN,
    CALL_ID_PATTERN,
    INPUT_HANDLE_PATTERN,
    OUTPUT_HANDLE_PATTERN,
    RUN_ID_PATTERN,
    SESSION_PATTERN,
    TASK_ID_PATTERN,
)
from ddagent.timeutil import parse_iso


def exact_pattern(body: str) -> str:
    # '$' alone also matches before a trailing newline; this is a true end anchor
    # supported by Python and JSON Schema's ECMA-262 regex dialect.
    return rf"^(?:{body})$(?![\s\S])"


def validate_utc_timestamp(value: str) -> str:
    if not value.endswith("Z"):
        raise ValueError("timestamp must be UTC ISO 8601 ending in Z")
    parse_iso(value)  # Reject impossible dates as well as malformed timestamps.
    return value


UtcTimestamp = Annotated[
    str,
    StringConstraints(pattern=exact_pattern(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z")),
    AfterValidator(validate_utc_timestamp),
    Field(json_schema_extra={"format": "date-time"}),
]
Sha256 = Annotated[str, StringConstraints(pattern=exact_pattern(r"[0-9a-f]{64}"))]
RunId = Annotated[str, StringConstraints(pattern=exact_pattern(RUN_ID_PATTERN))]
TaskId = Annotated[str, StringConstraints(pattern=exact_pattern(TASK_ID_PATTERN))]
AttemptId = Annotated[str, StringConstraints(pattern=exact_pattern(ATTEMPT_ID_PATTERN))]
SessionToken = Annotated[str, StringConstraints(pattern=exact_pattern(SESSION_PATTERN))]
CallId = Annotated[str, StringConstraints(pattern=exact_pattern(CALL_ID_PATTERN))]
InputHandleStr = Annotated[str, StringConstraints(pattern=exact_pattern(INPUT_HANDLE_PATTERN))]
OutputHandleStr = Annotated[str, StringConstraints(pattern=exact_pattern(OUTPUT_HANDLE_PATTERN))]
HandleStr = Annotated[
    str, StringConstraints(pattern=exact_pattern(rf"{INPUT_HANDLE_PATTERN}|{OUTPUT_HANDLE_PATTERN}"))
]
NonNegativeInt = Annotated[int, Field(ge=0)]
Seconds = Annotated[float, Field(ge=0)]
Group = Literal["G0", "G1", "G2", "G3", "DEMO", "RGOLD"]
Profile = Literal["base", "bind", "full", "replay"]
State = Literal["open", "submitted", "closed", "expired", "infra_aborted", "aborted"]
Client = Literal["local_runner", "g0", "agentarts_batch", "agentarts_demo", "rgold", "faults"]
SubmittedBy = Literal["agent", "fallback"]
Verdict = Literal["accepted", "rejected", "accepted_unverified"]
Role = Literal["pre_image", "post_image", "temporal_image", "vector_layer", "raster_layer", "other"]
ArtifactKind = Literal["raster_mask", "vector", "table", "json"]
Category = Literal["perception", "stat", "vector_op", "calc", "poi"]
Source = Literal["tool", "data", "model", "platform"]
ErrorCode = Literal[
    "E-01", "E-02", "E-03", "E-04", "E-05", "E-06", "E-07", "E-08", "E-09",
    "E-10", "E-11", "E-12", "E-13", "E-14", "E-15", "E-16", "E-17",
]
Check = Literal[
    "S0", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8",
    "Q1", "Q2", "Q3", "Q4", "Q5", "A1", "A2", "A3",
]


class FixedModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, regex_engine="python-re", serialize_by_alias=True,
        # Preserve non-finite floats in Any until canonical_json rejects them;
        # Pydantic's default would silently turn them into null in JSON mode.
        ser_json_inf_nan="constants",
    )


class Record(FixedModel):
    schema_version: Literal["1.0"] = "1.0"


class Scope(FixedModel):
    run_id: RunId
    task_id: TaskId
    attempt_id: AttemptId
    session: SessionToken
