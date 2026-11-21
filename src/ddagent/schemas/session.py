"""Session state and input receipts (02 §4)."""

from typing import Annotated, Any

from pydantic import Field

from ddagent.schemas.common import (
    AttemptId,
    Client,
    FixedModel,
    Group,
    InputHandleStr,
    NonNegativeInt,
    Profile,
    Record,
    Role,
    RunId,
    SessionToken,
    Sha256,
    State,
    SubmittedBy,
    TaskId,
    UtcTimestamp,
)


class StateTransition(FixedModel):
    state: State
    at: UtcTimestamp
    reason: str


class Session(Record):
    session: SessionToken
    run_id: RunId
    task_id: TaskId
    attempt_id: AttemptId
    group: Group
    profile: Profile
    created_at: UtcTimestamp
    deadline_at: UtcTimestamp
    state: State
    state_history: list[StateTransition]
    next_step: NonNegativeInt
    answer_retries_left: NonNegativeInt
    submitted_by: SubmittedBy | None
    public_task_sha256: Sha256
    client: Client


class DeclaredInput(FixedModel):
    modality: str | None
    pixel_size_m: float | None
    spatial_coordinate_system: str | None
    band_info: Any
    timestamp: UtcTimestamp | None


class FileInfo(FixedModel):
    format: str
    width: NonNegativeInt | None
    height: NonNegativeInt | None
    bands: NonNegativeInt | None
    dtype: str | None
    crs: str | None
    transform: Annotated[list[float], Field(min_length=6, max_length=6)] | None
    is_projected: bool | None
    linear_unit: str | None
    feature_count: NonNegativeInt | None


class InputRecord(Record):
    handle: InputHandleStr
    role: Role
    rel_path: str
    abs_path: str
    sha256: Sha256
    declared: DeclaredInput
    file: FileInfo
    frame: str
