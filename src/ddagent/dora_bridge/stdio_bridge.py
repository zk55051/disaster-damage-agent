"""Owned stdio services using MCP 1.27.0 ClientSession.

API source: mcp/client/stdio/__init__.py, mcp/client/session.py,
mcp/shared/session.py and mcp/os/{win32,posix}/utilities.py (1.27.0).
The transport follows the SDK JSONL/memory-stream design, exposing the process
handle absent from stdio_client's public return value. Platform spawn/Job Object
and tree termination use that pinned SDK. A dedicated task enters AND exits all
AnyIO cancel scopes for each service; callers communicate through a queue.
"""

import asyncio
import copy
import json
import math
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

import anyio
from anyio.streams.text import TextReceiveStream
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import (
    _create_platform_compatible_process,
    _get_executable_command,
    _terminate_process_tree,
    get_default_environment,
)
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage

from ddagent.data.roots import verify_public_root
from ddagent.dora_bridge.base import BridgeResult, TaskLock
from ddagent.dora_bridge.normalize import normalize_tool_arguments
from ddagent.dora_bridge.paths import session_directory, unaliased_child
from ddagent.schemas.tool_contracts import ContractsDocument
from ddagent.timeutil import utc_now_iso


def _cause(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
        exc = exc.exceptions[0]
    return exc


async def _wait_process(process):
    # SDK FallbackProcess.wait uses a non-abandoning blocking worker. Poll its
    # Popen instead so shutdown deadlines still work under Windows Selector.
    if hasattr(process, "popen"):
        while process.popen.poll() is None:
            await anyio.sleep(.01)
        return process.popen.returncode
    return await process.wait()


async def _shutdown(process, grace_s: float, *, abort: bool = False) -> None:
    """Close stdin, bounded terminate/kill AND reap; always close the W job."""
    with anyio.CancelScope(shield=True):
        try:
            if abort:
                # An expired startup/RPC has no work left to drain. Kill the
                # owned tree before waiting on a blocked Windows pipe reader.
                await _terminate_process_tree(process, timeout_seconds=0)
            if process.stdin:
                await process.stdin.aclose()
            with anyio.move_on_after(grace_s) as grace:
                await _wait_process(process)
            if not abort and (grace.cancel_called or sys.platform == "win32"):
                await _terminate_process_tree(process, timeout_seconds=grace_s)
            with anyio.move_on_after(grace_s) as terminated:
                await _wait_process(process)
            if terminated.cancel_called:
                process.kill()
                with anyio.fail_after(grace_s):
                    await _wait_process(process)
        except ProcessLookupError:
            pass


@asynccontextmanager
async def _transport(params: StdioServerParameters, errlog: TextIO, owner, grace_s: float):
    rx_send, rx = anyio.create_memory_object_stream(0)
    tx, tx_recv = anyio.create_memory_object_stream(0)
    process = None
    reaped = False
    try:
        process = await _create_platform_compatible_process(
            command=_get_executable_command(params.command), args=params.args,
            env={**get_default_environment(), **(params.env or {})}, errlog=errlog, cwd=params.cwd)
        owner.process = process

        async def reader():
            try:
                async with rx_send:
                    buffer = ""
                    async for chunk in TextReceiveStream(process.stdout, encoding=params.encoding):
                        lines = (buffer + chunk).split("\n")
                        buffer = lines.pop()
                        for line in lines:
                            try:
                                message = SessionMessage(JSONRPCMessage.model_validate_json(line))
                            except Exception as exc:
                                message = exc
                            await rx_send.send(message)
            except (anyio.ClosedResourceError, anyio.BrokenResourceError):
                pass

        async def writer():
            try:
                async with tx_recv:
                    async for message in tx_recv:
                        await process.stdin.send((message.message.model_dump_json(
                            by_alias=True, exclude_none=True) + "\n").encode(params.encoding))
            except (anyio.ClosedResourceError, anyio.BrokenResourceError):
                pass

        async with anyio.create_task_group() as group:
            group.start_soon(reader)
            group.start_soon(writer)
            try:
                yield rx, tx
            finally:
                await _shutdown(process, grace_s, abort=owner.aborting)
                reaped = True
                group.cancel_scope.cancel()
    finally:
        with anyio.CancelScope(shield=True):
            if process is not None:
                if not reaped:
                    await _shutdown(process, grace_s, abort=True)
                if hasattr(process, "aclose"):
                    await process.aclose()
                else:  # SDK Windows SelectorEventLoop fallback
                    for stream in (process.stdin, process.stdout):
                        if stream:
                            await stream.aclose()
            for stream in (rx_send, rx, tx, tx_recv):
                await stream.aclose()


@dataclass
class _Request:
    tool: str
    args: dict
    timeout_s: float
    reply: asyncio.Future


class _Service:
    def __init__(self, params, startup_s, shutdown_s, errlog):
        self.params, self.startup_s, self.shutdown_s, self.errlog = params, startup_s, shutdown_s, errlog
        self.process = None
        self.queue = asyncio.Queue()
        self.ready = asyncio.get_running_loop().create_future()
        self.active_scope = None
        self.closing = False
        self.aborting = False
        self.task = asyncio.create_task(self._run(), name="ddagent-stdio-owner")

    @property
    def pid(self):
        return self.process.pid if self.process is not None else None

    def alive(self):
        if self.task.done() or self.closing or self.process is None:
            return False
        if hasattr(self.process, "returncode"):
            return self.process.returncode is None
        return self.process.popen.poll() is None

    async def _run(self):
        pending = None
        failure = None
        try:
            async with _transport(self.params, self.errlog, self, self.shutdown_s) as (read, write):
                async with ClientSession(read, write) as session:
                    if self.closing:
                        raise ConnectionError("bridge service stopped")
                    with anyio.CancelScope() as scope:
                        self.active_scope = scope
                        try:
                            with anyio.fail_after(self.startup_s):
                                await session.initialize()
                        except TimeoutError:
                            self.aborting = True
                            raise
                        finally:
                            self.active_scope = None
                    if scope.cancel_called:
                        raise ConnectionError("bridge service stopped")
                    self.ready.set_result(None)
                    while not self.closing:
                        pending = await self.queue.get()
                        if pending is None:
                            break
                        with anyio.CancelScope() as scope:
                            self.active_scope = scope
                            try:
                                with anyio.fail_after(pending.timeout_s):
                                    response = await session.call_tool(pending.tool, pending.args)
                            except TimeoutError:
                                self.aborting = True
                                raise
                            finally:
                                self.active_scope = None
                        if scope.cancel_called:
                            raise ConnectionError("bridge service stopped")
                        if not pending.reply.done():
                            pending.reply.set_result(response)
                        pending = None
        except BaseException as exc:
            failure = _cause(exc)
        finally:
            failure = failure or ConnectionError("bridge service stopped")
            if not self.ready.done():
                self.ready.set_exception(failure)
            if pending is not None and not pending.reply.done():
                pending.reply.set_exception(failure)
            while not self.queue.empty():
                request = self.queue.get_nowait()
                if request is not None and not request.reply.done():
                    request.reply.set_exception(failure)

    async def open(self):
        try:
            await asyncio.shield(self.ready)
        except BaseException:
            await self.close(abort=True)
            if self.ready.done() and not self.ready.cancelled():
                self.ready.exception()
            raise

    async def call(self, tool, args, timeout_s):
        if not self.alive():
            raise ConnectionError("service exited")
        reply = asyncio.get_running_loop().create_future()
        self.queue.put_nowait(_Request(tool, args, timeout_s, reply))
        try:
            return await asyncio.shield(reply)
        except BaseException:
            await self.close(abort=True)
            if reply.done() and not reply.cancelled():
                reply.exception()
            raise

    async def close(self, *, abort=False):
        self.closing = True
        self.aborting |= abort
        if self.active_scope is not None:
            self.active_scope.cancel()
        self.queue.put_nowait(None)
        with anyio.CancelScope(shield=True):
            try:
                await asyncio.wait_for(asyncio.shield(self.task), self.shutdown_s * 4 + 1)
            except TimeoutError:
                if self.process is not None:
                    await _shutdown(self.process, self.shutdown_s)
                self.task.cancel()
                await asyncio.wait_for(asyncio.shield(self.task), self.shutdown_s * 3 + 1)


def parse_result(result) -> tuple[dict | None, str | None]:
    raw = next((block.text for block in result.content if block.type == "text"), None)
    parsed = result.structuredContent
    # Q-007: human approved 2026-11-21. FastMCP 3.2.3 base.py L315–320
    # wraps scalar return annotations; DORA returns a JSON object as str.
    # Decode only this exact shape, never prefer conflicting text content.
    if isinstance(parsed, dict) and set(parsed) == {"result"} and isinstance(parsed["result"], str):
        try:
            unwrapped = json.loads(parsed["result"])
        except ValueError:
            unwrapped = None
        if isinstance(unwrapped, dict):
            parsed = unwrapped
    if parsed is None and raw is not None:
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            parsed = None
    return parsed if isinstance(parsed, dict) else None, raw


class StdioBridge(TaskLock):
    synthetic = False

    def __init__(self, temp_root: str | Path, data_public: str | Path,
                 contracts: ContractsDocument | str | Path, *, mode: str = "persistent",
                 servers=("perception", "analysis", "calculate"), cuda_visible_devices: str = "0",
                 startup_timeout_s: float = 60, shutdown_timeout_s: float = 2,
                 command_factory: Callable[[str, Path, dict], StdioServerParameters] | None = None,
                 errlog: TextIO | None = None) -> None:
        super().__init__()
        if mode not in {"persistent", "per_call"}:
            raise ValueError("unknown bridge mode")
        if any(not math.isfinite(n) or n <= 0 for n in (startup_timeout_s, shutdown_timeout_s)):
            raise ValueError("lifecycle timeouts must be finite and positive")
        self.temp_root, self.data_public = Path(temp_root).resolve(), Path(data_public).resolve(strict=True)
        verify_public_root(self.data_public)
        if not isinstance(contracts, ContractsDocument):
            contracts = ContractsDocument.model_validate_json(Path(contracts).read_text(encoding="utf-8"))
        self.contracts = contracts
        self.routes = {name: contract.server.lower() for name, contract in contracts.tools.items()}
        self.aliases = {contract.alias: name for name, contract in contracts.tools.items()}
        self.servers = tuple(servers)
        if len(set(self.servers)) != len(self.servers) or any(not s.isidentifier() for s in self.servers):
            raise ValueError("invalid bridge servers")
        self.mode, self.cuda_visible_devices = mode, cuda_visible_devices
        self.startup_timeout_s, self.shutdown_timeout_s = startup_timeout_s, shutdown_timeout_s
        self.command_factory, self.errlog = command_factory, errlog or sys.stderr
        self._services: dict[str, _Service] = {}
        self._lifecycle_lock = asyncio.Lock()
        self._startup_scope: anyio.CancelScope | None = None
        self._started = False
        self._model = None
        self._prepared = None

    def parameters(self, server: str) -> StdioServerParameters:
        env = {"DORA_DATA": str(self.data_public), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
               "PYTHONDONTWRITEBYTECODE": "1", "FASTMCP_SHOW_SERVER_BANNER": "false",
               "FASTMCP_CHECK_FOR_UPDATES": "off", "FASTMCP_LOG_LEVEL": "WARNING"}
        if server == "perception":
            env.update(CUDA_VISIBLE_DEVICES=self.cuda_visible_devices, DORA_GPU_SLOT="0")
        if self.command_factory is not None:
            return self.command_factory(server, self.temp_root, env)
        return StdioServerParameters(command=sys.executable,
                                     args=["-m", f"dora.tools.{server}", "--temp_dir", str(self.temp_root)], env=env)

    def _route(self, tool: str) -> tuple[str, str]:
        tool = self.aliases.get(tool, tool)
        if tool not in self.routes or self.routes[tool] not in self.servers:
            raise ValueError("tool has no enabled contract route")
        return tool, self.routes[tool]

    async def start(self) -> None:
        async with self._lifecycle_lock:
            if self._started:
                return
            with anyio.CancelScope() as scope:
                self._startup_scope = scope
                try:
                    # Manifest hashing is read-only. An expired caller can leave
                    # the worker to finish without ever publishing a process.
                    await anyio.to_thread.run_sync(verify_public_root, self.data_public, abandon_on_cancel=True)
                    self.temp_root.mkdir(parents=True, exist_ok=True)
                    self._started = True
                    if self.mode == "persistent":
                        for server in self.servers:
                            await self._ensure(server)
                except BaseException:
                    await self._stop_services(abort=True)
                    raise
                finally:
                    self._startup_scope = None
            if scope.cancel_called:
                raise ConnectionError("bridge stopped during startup")

    async def stop(self) -> None:
        with anyio.CancelScope(shield=True):
            if self._startup_scope is not None:
                self._startup_scope.cancel()
            async with self._lifecycle_lock:
                await self._stop_services(abort=False)

    async def _stop_services(self, *, abort):
        self._started = False
        with anyio.CancelScope(shield=True):
            for server in tuple(self._services):
                await self._close(server, abort=abort)
        self._model = None

    async def _close(self, server, *, abort=False):
        service = self._services.pop(server, None)
        if service is not None:
            await service.close(abort=abort)
        if server == "perception":
            self._model = None

    async def _ensure(self, server):
        if not self._started:
            raise ConnectionError("bridge is not running")
        service = self._services.get(server)
        if service is None or not service.alive():
            await self._close(server)
            service = _Service(self.parameters(server), self.startup_timeout_s, self.shutdown_timeout_s, self.errlog)
            self._services[server] = service
            await service.open()
        return service

    def alive(self) -> dict[str, bool]:
        return {server: server in self._services and self._services[server].alive() for server in self.servers}

    def service_states(self) -> dict[str, str]:
        return {server: ("alive" if self._services[server].alive() else "dead")
                if server in self._services else "not_started" if self._started and self.mode == "per_call"
                else "stopped" for server in self.servers}

    def pids(self) -> dict[str, int | None]:
        return {server: self._services[server].pid if server in self._services else None for server in self.servers}

    @asynccontextmanager
    async def service(self, tool: str) -> AsyncIterator[int | None]:
        """Keep the target process alive for baseline/call/final sampling.

        per_call starts a fresh process here and closes it on context exit.
        Lifecycle time is reported apart from RPC time; call reuses this process.
        """
        self._require_lock()
        _, server = self._route(tool)
        if self._prepared is not None:
            raise RuntimeError("a service sampling context is already active")
        service = await self._ensure(server)
        self._prepared = server
        try:
            yield service.pid
        finally:
            self._prepared = None
            if self.mode == "per_call":
                await self._close(server)

    async def call(self, tool: str, args: dict, session_dir_id: str, timeout_s: float) -> BridgeResult:
        self._require_lock()
        tool, server = self._route(tool)
        if not isinstance(args, dict) or not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("arguments must be a mapping and timeout finite and positive")
        directory = session_directory(self.temp_root, session_dir_id)
        session_file = unaliased_child(self.temp_root, ".session")
        if self._prepared is not None and self._prepared != server:
            raise RuntimeError("prepared service does not match call route")
        started = utc_now_iso()
        parsed = raw = error = pid = None
        cold = False
        try:
            service = await self._ensure(server)
            pid = service.pid
            cold = server == "perception" and self._model != tool
            directory.mkdir(parents=True, exist_ok=True)
            session_file.write_text(session_dir_id, encoding="utf-8", newline="\n")
            response = await service.call(tool, normalize_tool_arguments(copy.deepcopy(args)), timeout_s)
            parsed, raw = parse_result(response)
            if server == "perception":
                self._model = tool
        except asyncio.CancelledError:
            with anyio.CancelScope(shield=True):
                await self._close(server)
            raise
        except Exception as exc:
            error = "tool call timed out" if isinstance(exc, TimeoutError) else f"{type(exc).__name__}: {exc}"
            await self._close(server)
            if self.mode == "persistent" and self._started:
                try:
                    await self._ensure(server)
                except Exception as restart:
                    error += f"; restart failed: {type(restart).__name__}: {restart}"
        finally:
            if self.mode == "per_call" and self._prepared is None:
                await self._close(server)
        return BridgeResult(tool=tool, parsed=parsed, raw_text=raw, started_at=started, ended_at=utc_now_iso(),
                            server=server, pid=pid, cold_start=cold, transport_error=error)
