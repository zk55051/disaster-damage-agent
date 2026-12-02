"""Registered optical cases run in independent resource, ledger, cache and bridge roots."""

import asyncio
import re
import secrets
from collections import OrderedDict

import anyio

from ddagent.config import GatewayConfig, PathsConfig
from ddagent.contracts.loader import Contracts
from ddagent.data.io import json_bytes
from ddagent.dora_bridge.base import Bridge
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.dora_bridge.stdio_bridge import StdioBridge
from ddagent.gateway.executor import Executor, observation_error
from ddagent.gateway.parameters import validate_args
from ddagent.gateway.schema_profiles import exposed_names, strict_schemas
from ddagent.gateway.sessions import NewSession, SessionStore
from ddagent.guards.post import BUILDING_CLASSES
from ddagent.hashing import sha256_bytes
from ddagent.ledger import store as disk
from ddagent.product.cases import CaseRegistry, RegisteredCase
from ddagent.product.fields import REPORT_FIELDS
from ddagent.product.settings import validate_product
from ddagent.schemas.errors import make_error
from ddagent.schemas.public_task import InputRef, PublicTask


def case_task(case: RegisteredCase) -> PublicTask:
    # The ledger's frozen Scope type ends in _taskN. This private persistence
    # key never enters a benchmark manifest, registry or tool-open whitelist.
    inputs, handles = {}, {}
    for role, relative in (("pre_image", case.pre_rel), ("post_image", case.post_rel)):
        handle = f"@in.{role}.image_path"
        inputs[role] = {"image_path": handle, "modality": "optical", "pixel_size_m": case.gsd_m,
                        "band_info": ["R", "G", "B"]}
        handles[handle] = InputRef(keypath=[role, "image_path"], rel_path=relative, role=role)
    info = {key: getattr(case, key) for key in
            ("case_id", "name", "source", "gsd_m", "modality", "weight_sha256", "demo_xbd")}
    return PublicTask(task_id=case.case_id + "_task0", sample_id=case.case_id, event_id=case.case_id,
        split="dev", task_category="建筑损毁案例", task_category_code="case",
        question="分析已登记的灾前、灾后影像，按案例报告字段提交已计算的结果。",
        answer_fields=dict(REPORT_FIELDS), answer_format={},
        metadata={"case": info, "input_data": inputs, "classes": {"building_damage": dict(BUILDING_CLASSES)}},
        input_handles=handles, source_sha256=case.manifest_sha256)


class CaseStore(SessionStore):
    def __init__(self, config: GatewayConfig, paths: PathsConfig, case: RegisteredCase) -> None:
        super().__init__(config, paths)
        self.case = case

    def session_task(self, request: NewSession) -> tuple[PublicTask, str]:
        task = case_task(self.case)
        if request.group != "DEMO" or request.split != "dev" or request.task_id != task.task_id:
            raise ValueError("invalid case scope")
        return task, sha256_bytes(json_bytes(self.redact(task.model_dump(mode="json"))))


class CaseRuntime:
    """Serialize tool execution while retaining recently used case-specific bridges."""

    def __init__(self, config: GatewayConfig, paths: PathsConfig, contracts: Contracts, prototype: Bridge | None) -> None:
        registry, self.root = validate_product(config, paths)
        self.config, self.contracts, self.paths = config, contracts, paths
        self.prototype = prototype
        self.schemas, self.gateway_schemas = strict_schemas(contracts, config.demo.enabled)
        self.exposed = frozenset(exposed_names(config, contracts))
        self.registry = CaseRegistry(registry, paths.data_public)
        self.executors: dict[str, Executor] = {}
        self.by_session: dict[str, Executor] = {}
        # Oldest first. An unfinished start/stop still owns a slot until reaped.
        self._residents: OrderedDict[Bridge, bool] = OrderedDict()
        self.lock = asyncio.Lock()
        self.ready = False

    def _load_case(self, case: RegisteredCase) -> Executor:
        cached = self.executors.get(case.case_id)
        if cached is not None:
            if cached.sessions.case != case:
                raise ValueError("case registration changed")
            return cached
        root = disk.child(self.root, case.case_id)
        root.mkdir(exist_ok=True)
        paths = self.paths.model_copy(update={"data_public": case.public_root,
            "runs_root": disk.child(root, "runs"), "cache_root": disk.child(root, "cache"),
            "bridge_tmp": disk.child(root, "bridge")})
        paths.cache_root.mkdir(exist_ok=True)
        store = CaseStore(self.config, paths, case)
        store.load()
        if isinstance(self.prototype, FakeBridge):
            bridge = FakeBridge(paths.bridge_tmp, fault=self.prototype.fault)
        else:
            bridge = StdioBridge(paths.bridge_tmp, case.public_root, contracts=self.contracts,
                                 mode=self.config.bridge.mode, servers=self.config.bridge.servers,
                                 cuda_visible_devices=self.config.bridge.cuda_visible_devices)
        runner = Executor(self.config, self.contracts, store, bridge, activate_bridge=self._activate)
        runner.cache.load_index()
        if self.by_session.keys() & store.sessions.keys():
            raise ValueError("duplicate persisted session")
        self.executors[case.case_id] = runner
        self.by_session.update(dict.fromkeys(store.sessions, runner))
        return runner

    def load(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for item in self.root.iterdir():
            # A previously opened case and its registered resources must still
            # resolve before its sessions can be served after a restart.
            path = disk.child(self.root, item.name)
            if not path.is_dir():
                raise ValueError("unexpected product runtime entry")
            self._load_case(self.registry.open(item.name))
        self.ready = True

    def find_store(self, token: str) -> CaseStore | None:
        runner = self.by_session.get(token) if isinstance(token, str) else None
        return runner.sessions if runner else None

    async def stop(self) -> None:
        async with self.lock:
            self.ready = False
            failures = []
            for bridge in tuple(self._residents):
                try:
                    await self._stop_bridge(bridge)
                except Exception as exc:
                    failures.append(exc)
            if failures:
                raise ExceptionGroup("case bridge shutdown failed", failures)

    async def _stop_bridge(self, bridge: Bridge) -> None:
        self._residents[bridge] = False
        with anyio.CancelScope(shield=True):
            await bridge.stop()
            del self._residents[bridge]

    def bridge_health(self) -> dict:
        services = {}
        for bridge, started in self._residents.items():
            for server, alive in bridge.alive().items():
                services[server] = services.get(server, True) and started and alive
        return {"started": any(self._residents.values()), "servers_alive": services,
                "resident_cases": sum(self._residents.values()),
                "max_resident_cases": self.config.product.max_resident_cases}

    async def _activate(self, bridge: Bridge) -> None:
        # Called only after P1/S0 and repeat/cache checks, inside the executor
        # transaction and runtime lock. Constructor/start errors enter its ledger.
        if self._residents.get(bridge):
            self._residents.move_to_end(bridge)
            return
        if bridge in self._residents:
            await self._stop_bridge(bridge)
        elif len(self._residents) >= self.config.product.max_resident_cases:
            await self._stop_bridge(next(iter(self._residents)))
        self._residents[bridge] = False
        try:
            await bridge.start()
        except BaseException:
            await self._stop_bridge(bridge)
            raise
        self._residents[bridge] = True

    async def handle_call(self, alias: str, arguments: dict) -> dict:
        public_alias = alias if re.fullmatch(r"[A-Za-z0-9_]{1,128}", alias) else "unknown"
        if alias not in self.exposed:
            return observation_error(public_alias, 0, make_error("E-01", "tool is not exposed"))
        # Serialise switching native processes with the complete executor call,
        # including file publication; a case switch cannot interrupt a commit.
        async with self.lock:
            with anyio.CancelScope(shield=True):
                if not self.ready:
                    return observation_error(public_alias, 0, make_error("E-10", "case runtime unavailable"), failed=True)
                if alias == "task_open":
                    if not validate_args(arguments, self.gateway_schemas[alias]):
                        return observation_error(alias, 0, make_error("E-01", "invalid case open request"))
                    return await self._open(arguments["task_id"])
                store = self.find_store(arguments.get("session"))
                if store is None:
                    return observation_error(alias, 0, make_error("E-05", "unknown case session"))
                runner = self.by_session[arguments["session"]]
                return await runner.handle_call(alias, arguments)

    async def _open(self, case_id: str) -> dict:
        try:
            case = await anyio.to_thread.run_sync(self.registry.open, case_id)
        except (ValueError, OSError, KeyError, TypeError):
            return observation_error("task_open", 0, make_error("E-05", "unknown or unavailable registered case"))
        try:
            runner = await anyio.to_thread.run_sync(self._load_case, case)
            session, _ = await runner.sessions.create(NewSession(run_id="report-" + secrets.token_hex(12),
                task_id=case_id + "_task0", group="DEMO", client=self.config.product.client))
            self.by_session[session.session] = runner
            return await runner.call_in_session(session, "task_open", "task_open",
                                                 {"task_id": case_id, "session": session.session})
        except (ValueError, OSError, RuntimeError):
            return observation_error("task_open", 0, make_error("E-16", "案例会话未完成。"), failed=True)
