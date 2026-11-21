"""Typed ledger artifacts (02 §5.1)."""

from ddagent.schemas.common import (
    ArtifactKind,
    CallId,
    Category,
    FixedModel,
    HandleStr,
    NonNegativeInt,
    OutputHandleStr,
    Record,
    Sha256,
    UtcTimestamp,
)


class Producer(FixedModel):
    tool: str
    step_idx: NonNegativeInt
    category: Category


class ArtifactInput(FixedModel):
    param: str
    handle: HandleStr
    sha256: Sha256


class ArtifactCache(FixedModel):
    hit: bool
    cache_key: Sha256 | None


class Artifact(Record):
    handle: OutputHandleStr
    key: str
    call_id: CallId
    output_key: str
    kind: ArtifactKind
    producer: Producer
    inputs: list[ArtifactInput]
    path: str
    sha256: Sha256
    format: str
    size_bytes: NonNegativeInt
    # Raster-only fields may be absent on vector/table/json artifacts.
    shape: list[NonNegativeInt] | None = None
    dtype: str | None = None
    value_set: list[int | float] | None = None
    class_schema: dict[str, str] | None
    grid_source: HandleStr | None
    file_georeferenced: bool
    frame: str
    gsd_m: float | None
    gsd_source: str | None
    feature_count: NonNegativeInt | None
    valid_empty: bool
    warnings: list[str]
    cache: ArtifactCache
    created_at: UtcTimestamp
