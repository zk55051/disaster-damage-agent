"""Tool call records and Agent observations (02 §5)."""

from typing import Any, Literal

from ddagent.schemas.common import (
    ArtifactKind,
    CallId,
    FixedModel,
    Group,
    NonNegativeInt,
    OutputHandleStr,
    Profile,
    Record,
    Scope,
    Seconds,
    Sha256,
    UtcTimestamp,
)
from ddagent.schemas.errors import ErrorObject, GuardEvent


class Binding(FixedModel):
    arg: str
    llm_value: Any
    bound_value: Any
    source: str


class CallMetrics(FixedModel):
    started_at: UtcTimestamp
    ended_at: UtcTimestamp
    runtime_s: Seconds
    lock_wait_s: Seconds
    cold_start: bool
    peak_vram_mb: float | None
    vram_baseline_mb: float | None
    peak_rss_mb: float | None
    cache_hit: bool


class ObservationArtifact(FixedModel):
    handle: OutputHandleStr
    kind: ArtifactKind
    valid_empty: bool


class Observation(Record):
    status: Literal["ok", "rejected", "failed"]
    tool: str
    step: NonNegativeInt
    # Presence is significant: the examples omit different fields by status.
    result: dict[str, Any] | None = None
    artifacts: list[ObservationArtifact] = []
    notes: list[GuardEvent] = []
    error: ErrorObject | None = None
    hint: dict[str, Any] | None = None


class ToolCallRecord(Record):
    call_id: CallId
    step_idx: NonNegativeInt
    scope: Scope
    group: Group
    profile: Profile
    tool_alias: str
    tool: str
    llm_raw_args: dict[str, Any]
    resolved_args: dict[str, Any] | None
    bindings: list[Binding]
    status: Literal["SUCCEEDED", "FAILED", "REJECTED", "REPLAYED"]
    executed: bool
    idempotent_of: CallId | None
    error: ErrorObject | None
    guard_events: list[GuardEvent]
    shadow_events: list[GuardEvent]
    raw_output: dict[str, Any] | None
    outputs: list[OutputHandleStr]
    observation: dict[str, Any]
    metrics: CallMetrics
    cache_key: Sha256 | None
    idempotency_key: Sha256 | None
