"""Transport-level bridge contract shared by offline and future stdio bridges."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from ddagent.schemas.common import UtcTimestamp


class TaskLock:
    """Serial boundary shared by all services; ownership is a Task identity."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._lock_owner: asyncio.Task | None = None

    @asynccontextmanager
    async def locked(self) -> AsyncIterator[None]:
        if self._lock_owner is asyncio.current_task():
            raise RuntimeError("bridge lock is not reentrant")
        async with self._lock:
            self._lock_owner = asyncio.current_task()
            try:
                yield
            finally:
                self._lock_owner = None

    def _require_lock(self) -> None:
        assert self._lock_owner is asyncio.current_task(), "current calling task must hold bridge.locked()"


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
    def locked(self) -> AbstractAsyncContextManager[None]: ...
    def service(self, tool: str) -> AbstractAsyncContextManager[int | None]: ...
