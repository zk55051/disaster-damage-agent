"""Transport-level bridge contract shared by offline and future stdio bridges."""

from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from ddagent.schemas.common import UtcTimestamp


class BridgeResult(BaseModel):
    model_config = ConfigDict(extra="forbid", regex_engine="python-re")

    tool: str
    parsed: dict | None
    raw_text: str | None
    started_at: UtcTimestamp
    ended_at: UtcTimestamp
    server: str
    pid: int | None
    cold_start: bool
    transport_error: str | None


@runtime_checkable
class Bridge(Protocol):
    temp_root: Path

    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def call(self, tool: str, args: dict, session_dir_id: str, timeout_s: float) -> BridgeResult: ...
    def alive(self) -> dict[str, bool]: ...
