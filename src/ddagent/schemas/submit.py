"""Answer submission receipts (02 §6.2)."""

from typing import Any

from pydantic import Field

from ddagent.schemas.common import FixedModel, NonNegativeInt, Record, SubmittedBy, UtcTimestamp, Verdict
from ddagent.schemas.errors import GuardEvent


class RewrittenField(FixedModel):
    from_: Any = Field(alias="from", serialization_alias="from")
    to: Any
    ref: str


class SubmitRecord(Record):
    seq: NonNegativeInt
    at: UtcTimestamp
    submitted_by: SubmittedBy
    answer: dict[str, Any]
    evidence: dict[str, Any] | None
    verdict: Verdict
    events: list[GuardEvent]
    shadow_events: list[GuardEvent]
    rewritten: dict[str, RewrittenField]
    retries_left_after: NonNegativeInt
    evidence_url: str | None
