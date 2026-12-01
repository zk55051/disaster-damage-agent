"""Executor ownership, persistence, schema and fault injection on synthetic inputs."""

import asyncio
import json
import time
from contextlib import asynccontextmanager, nullcontext
from datetime import timedelta

import pytest

from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.gateway import executor as module
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession
from ddagent.ledger import store as disk
from ddagent.schemas.calls import ToolCallRecord
from ddagent.timeutil import parse_iso, utc_now_iso

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}


async def session(case, index=0):
    return (await case.store.create(NewSession(run_id="executor", task_id=f"synthetic_{index}_task0", group="G2")))[0]


async def call(case, state, alias="seg_building_damage", **args):
    return await case.executor.handle_call(alias, {"session": state.session, **(args or SEG)})


@pytest.mark.anyio
@pytest.mark.parametrize("args,code", [
    ({"pre_image_path": "/etc/passwd", "post_image_path": "@in.post_image.image_path"}, "E-05"),
    ({"pre_image_path": "@s9.mask_path", "post_image_path": "@in.post_image.image_path"}, "E-05"),
    ({"pre_image_path": "@in.pre_image.image_path"}, "E-01"),
    ({**SEG, "extra": 1}, "E-01"),
    ({**SEG, "pre_image_path": 7}, "E-01"),
])
async def test_schema_and_scope_rejections_are_recorded(gateway_case, args, code):
    c = gateway_case
    state = await session(c)
    result = await call(c, state, **args)
    assert result["status"] == "rejected" and result["error"]["code"] == code
    record = c.store.calls[state.session][0]
    assert record.step_idx == 0 and not record.executed and record.resolved_args is None
    assert record.guard_events[0].check == ("P1" if code == "E-01" else "S0")
    assert ToolCallRecord.model_validate_json((c.store.directory(state) / "calls.jsonl").read_text()) == record


@pytest.mark.anyio
async def test_unknown_closed_and_expired_steps(gateway_case):
    c = gateway_case
    unknown = await c.executor.handle_call("calc_div", {"session": "no-such-session", "a": 1, "b": 2})
    assert unknown["error"]["code"] == "E-05" and unknown["error"]["message"] == "unknown session"
    assert not list(c.paths.runs_root.iterdir())
    state = await session(c)
    state.deadline_at = (parse_iso(utc_now_iso()) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    for step in range(2):
        result = await call(c, state)
        assert result["error"]["code"] == "E-11" and result["step"] == step
    assert state.state == "expired" and state.next_step == 2 and len(c.store.calls[state.session]) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("fault,code,subcode", [
    ({"stub": "CUDA out of memory /private/model.bin"}, "E-06", "oom"),
    ({"error_key": "failed at C:/private/model.bin"}, "E-06", None),
    ({"crash": True}, "E-10", None),
    ({"slow": .2}, "E-11", None),
    ({"no_output_file": True}, "E-16", None),
])
async def test_failures_do_not_register_handles(gateway_case, fault, code, subcode, monkeypatch):
    c = gateway_case
    c.bridge.fault = fault
    c.config.bridge.step_timeout_s = .05 if "slow" in fault else 5.
    if "slow" in fault:
        # Exercise the RPC stall even on hosts where NVML/psutil baseline
        # collection alone exceeds this synthetic 50 ms step budget.
        monkeypatch.setattr(module, "ResourceSampler", lambda *args, **kwargs: nullcontext())
    state = await session(c)
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["status"] == "failed" and result["error"]["code"] == code
        assert result["error"].get("subcode") == subcode
        assert result["result"] is None and "/private/" not in json.dumps(result)
        assert c.store.artifacts[state.session] == {}
        record = c.store.calls[state.session][0]
        assert record.executed and record.outputs == [] and record.status == "FAILED"
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("value", ["", None, False, 0])
async def test_q1_error_key_presence_is_failure(gateway_case, value):
    c = gateway_case
    state = await session(c)
    original = c.bridge.call

    async def error(*args, **kwargs):
        result = await original(*args, **kwargs)
        result.parsed["error"] = value
        return result
    c.bridge.call = error
    await c.bridge.start()
    try:
        assert (await call(c, state))["error"]["code"] == "E-06"
        assert not c.store.artifacts[state.session]
    finally:
        await c.bridge.stop()

@pytest.mark.anyio
@pytest.mark.parametrize("alias,args", [
    ("calc_div", {"a": True, "b": 2}),
    ("ras_area", {"mask_path": "@in.pre_image.image_path", "pixel_size_m": .3, "classes": [True]}),
    ("ras_area", {"mask_path": "@in.pre_image.image_path", "pixel_size_m": .3, "classes": [1.5]}),
    ("calc_div", {"a": 1, "b": 2, "extra": 3}),
    ("unknown_tool", {"a": 1, "b": 2}),
])
async def test_strict_p1_does_not_coerce(gateway_case, alias, args):
    c = gateway_case
    state = await session(c)
    result = await c.executor.handle_call(alias, {"session": state.session, **args})
    assert result["error"]["code"] == "E-01" and not c.store.calls[state.session][0].executed


@pytest.mark.anyio
async def test_max_argument_budget(gateway_case):
    c = gateway_case
    state = await session(c)
    result = await c.executor.handle_call("calc_div", {"session": state.session, "a": "x" * 1048576, "b": 1})
    assert result["error"]["code"] == "E-01" and c.store.calls[state.session][0].llm_raw_args == {}


@pytest.mark.anyio
async def test_all_output_paths_and_tokens_hidden(gateway_case):
    c = gateway_case
    state = await session(c)
    original = c.bridge.call
    c.executor.secrets = ["synthetic-secret-value"]

    async def extra(*args, **kwargs):
        result = await original(*args, **kwargs)
        result.parsed["nested"] = {"input": args[1]["pre_image_path"],
                                   "unregistered": "C:/private/hidden.tif",
                                   "text": "failure at /private/hidden.tif",
                                   "token": "synthetic-secret-value"}
        return result
    c.bridge.call = extra
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["status"] == "ok"
        rendered = json.dumps(result)
        assert str(c.paths.data_public) not in rendered and "private" not in rendered and "secret-value" not in rendered
        assert result["result"]["nested"]["input"] == "@in.pre_image.image_path"
        assert result["result"]["nested"]["unregistered"] == "[redacted path]"
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_output_link_to_other_directory_is_rejected(gateway_case, directory_alias):
    c = gateway_case
    state = await session(c)
    victim = c.paths.bridge_tmp / "victim"
    victim.mkdir(parents=True)
    victim_file = victim / "mask.tif"
    victim_file.write_bytes(b"preserve")
    original = c.bridge.call

    async def linked(*args, **kwargs):
        result = await original(*args, **kwargs)
        path = __import__("pathlib").Path(result.parsed["mask_path"])
        redirected = path.parent / "redirect"
        directory_alias(redirected, victim)
        result.parsed["mask_path"] = str(redirected / victim_file.name)
        return result
    c.bridge.call = linked
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["error"]["code"] == "E-16" and victim_file.read_bytes() == b"preserve"
        assert not c.store.artifacts[state.session]
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_storage_unavailable_even_rollback_never_returns_success(gateway_case, monkeypatch):
    c = gateway_case
    state = await session(c)
    await c.bridge.start()
    write = disk.write_json

    def fail_ledger(path, value):
        if path.name == "artifacts.json":
            raise OSError("synthetic unavailable ledger")
        write(path, value)
    monkeypatch.setattr(disk, "write_json", fail_ledger)
    try:
        result = await call(c, state)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert not c.store.artifacts[state.session]
    finally:
        await c.bridge.stop()

@pytest.mark.anyio
async def test_failure_after_move_does_not_publish_artifacts(gateway_case, monkeypatch):
    c = gateway_case
    state = await session(c)

    def failed_observation(*args):
        raise ValueError("synthetic observation failure after commit")
    monkeypatch.setattr(c.executor, "_success", failed_observation)
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["error"]["code"] == "E-16" and not c.store.artifacts[state.session]
        assert c.store.calls[state.session][0].outputs == []
        assert not (c.store.directory(state) / "artifacts/c-0000").exists()
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_waiting_bridge_cannot_call_after_deadline(gateway_case):
    c = gateway_case
    state = await session(c)
    state.deadline_at = (parse_iso(utc_now_iso()) + timedelta(seconds=.03)).isoformat().replace("+00:00", "Z")
    await c.bridge.start()
    try:
        async with c.bridge.locked():
            pending = asyncio.create_task(call(c, state))
            await asyncio.sleep(.06)
        result = await pending
        assert result["error"]["code"] == "E-11" and state.state == "expired"
        assert not c.store.calls[state.session][0].executed
        assert not list(c.paths.bridge_tmp.glob("*/*.tif"))
    finally:
        await c.bridge.stop()


def test_append_fsync_failure_truncates_partial_line(tmp_path, monkeypatch):
    path = tmp_path / "calls.jsonl"
    disk.append_jsonl(path, {"original": True})
    before = path.read_bytes()

    def failure(fd):
        raise OSError("synthetic fsync failure")
    monkeypatch.setattr(disk.os, "fsync", failure)
    with pytest.raises(OSError, match="fsync"):
        disk.append_jsonl(path, {"new": True})
    assert path.read_bytes() == before


def test_replace_permission_error_retries_three_times(tmp_path, monkeypatch):
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"synthetic")
    replace = disk.os.replace
    attempts = []

    def transient(source, target):
        attempts.append(1)
        if len(attempts) <= 3:
            raise PermissionError("synthetic transient lock")
        replace(source, target)
    monkeypatch.setattr(disk.os, "replace", transient)
    monkeypatch.setattr(disk.time, "sleep", lambda seconds: None)
    disk.replace(src, dst)
    assert dst.read_bytes() == b"synthetic" and len(attempts) == 4

@pytest.mark.anyio
async def test_sdk_service_initialization_error_is_observation(gateway_case):
    from mcp.shared.exceptions import McpError
    from mcp.types import ErrorData

    c = gateway_case
    state = await session(c)

    @asynccontextmanager
    async def failed_service(tool):
        raise McpError(ErrorData(code=-32000, message="synthetic initialization error at /private"))
        yield
    c.bridge.service = failed_service
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["status"] == "failed" and result["error"]["code"] == "E-10"
        assert "/private" not in json.dumps(result)
        assert not c.store.calls[state.session][0].executed
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("phase", ["bridge lock", "tool service initialization", "tool transport"])
async def test_step_deadline_records_failure_and_releases_owned_lock(gateway_case, phase, monkeypatch):
    c = gateway_case
    state = await session(c)
    c.config.bridge.step_timeout_s = .25

    async def stall(*args):
        await asyncio.Event().wait()

    if phase == "tool service initialization":
        c.executor.activate_bridge = stall
    elif phase == "tool transport":
        monkeypatch.setattr(c.bridge, "call", stall)
    await c.bridge.start()
    try:
        if phase == "bridge lock":
            async with c.bridge.locked():
                # A different task owns the lock throughout the expired call.
                result = await asyncio.wait_for(call(c, state), 2)
                assert c.bridge._lock_owner is asyncio.current_task()
        else:
            result = await asyncio.wait_for(call(c, state), 2)
        assert c.bridge._lock_owner is None
        assert result["status"] == "failed" and result["error"]["code"] == "E-11"
        assert result["error"]["message"] == f"{phase} timed out"
        record = ToolCallRecord.model_validate_json((c.store.directory(state) / "calls.jsonl").read_text())
        assert record.executed == (phase == "tool transport")
        assert record.outputs == [] and record.status == "FAILED"
        if phase == "bridge lock":
            assert record.metrics.lock_wait_s >= .20
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_activation_consumes_rpc_budget_and_wall_clock_expiry_rejects_late_output(gateway_case, monkeypatch):
    c = gateway_case
    state = await session(c)
    c.config.bridge.step_timeout_s = 5
    await c.bridge.start()
    try:
        real_call = c.bridge.call
        clock_offset = timedelta()

        def wall_clock():
            return (parse_iso(utc_now_iso()) + clock_offset).isoformat().replace("+00:00", "Z")

        async def activate(bridge):
            nonlocal clock_offset
            clock_offset = timedelta(seconds=2)

        async def late_call(tool, args, session_dir, timeout_s):
            nonlocal clock_offset
            assert 0 < timeout_s <= 3
            result = await real_call(tool, args, session_dir, timeout_s)
            clock_offset = timedelta(seconds=8)
            return result

        c.executor.activate_bridge = activate
        monkeypatch.setattr(module, "utc_now_iso", wall_clock)
        monkeypatch.setattr(c.bridge, "call", late_call)
        result = await call(c, state)
        assert result["status"] == "failed" and result["error"]["code"] == "E-11"
        record = c.store.calls[state.session][0]
        assert record.executed and record.raw_output is None and not record.outputs
        assert not c.store.artifacts[state.session]
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_global_lock_covers_commit_and_session_steps(gateway_case, monkeypatch):
    c = gateway_case
    committing = False

    class TrackingBridge(FakeBridge):
        calls = 0

        async def call(self, *args, **kwargs):
            self._require_lock()
            assert not committing
            self.calls += 1
            return await super().call(*args, **kwargs)

        @asynccontextmanager
        async def locked(self):
            async with super().locked():
                yield
                assert not list(self.temp_root.rglob("*.tif"))

    c.bridge = TrackingBridge(c.paths.bridge_tmp)
    c.executor = Executor(c.config, c.contracts, c.store, c.bridge)
    original = module.commit_outputs

    def commit(*args, **kwargs):
        nonlocal committing
        assert c.bridge._lock_owner is not None
        committing = True
        try:
            time.sleep(.03)
            return original(*args, **kwargs)
        finally:
            committing = False
    monkeypatch.setattr(module, "commit_outputs", commit)
    states = [await session(c, i) for i in range(2)]
    await c.bridge.start()
    try:
        results = await asyncio.gather(*(call(c, state) for state in states for _ in range(2)))
        assert all(r["status"] == "ok" for r in results), results
        assert [r["step"] for r in results] == [0, 0, 0, 0]  # T08 replays the original Observation.
        assert c.bridge.calls == 2
        assert all([r.status for r in c.store.calls[state.session]] == ["SUCCEEDED", "REPLAYED"] for state in states)
        files = [a.path for state in states for a in c.store.artifacts[state.session].values()]
        assert len(set(files)) == 2
        third = await session(c, 2)
        foreign = await c.executor.handle_call("ras_area", {"session": third.session,
            "mask_path": "@s0.mask_path", "pixel_size_m": .3, "classes": [3]})
        assert foreign["error"]["code"] == "E-05"
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_readonly_gateway_tools_do_not_take_bridge_lock(gateway_case):
    c = gateway_case
    first, second = await session(c), await session(c, 1)
    entered, release = asyncio.Event(), asyncio.Event()

    async def wait(*args):
        entered.set()
        await release.wait()
        return {}
    c.bridge.fault = wait
    await c.bridge.start()
    running = asyncio.create_task(call(c, first))
    try:
        await entered.wait()
        result = await asyncio.wait_for(c.executor.handle_call("meta_inspect_scene", {"session": second.session}), 2)
        assert result["status"] == "ok" and result["step"] == 0
        release.set()
        assert (await running)["status"] == "ok"
    finally:
        release.set()
        await running
        await c.bridge.stop()


@pytest.mark.anyio
async def test_record_precedes_success_and_failed_append_rolls_back(gateway_case, monkeypatch):
    c = gateway_case
    state = await session(c)
    append = disk.append_jsonl
    observed = []

    def inspect_append(path, record):
        assert not c.store.artifacts[state.session]
        assert c.bridge._lock_owner is not None
        observed.append(record["status"])
        append(path, record)
    monkeypatch.setattr(disk, "append_jsonl", inspect_append)
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["status"] == "ok" and observed == ["SUCCEEDED"]
        before = dict(c.store.artifacts[state.session])

        def fail(path, record):
            raise OSError("synthetic disk full")
        monkeypatch.setattr(disk, "append_jsonl", fail)
        result = await call(c, state)
        assert result["error"]["code"] == "E-16" and "artifacts" not in result
        assert c.store.artifacts[state.session] == before and state.state == "infra_aborted"
        assert not (c.store.directory(state) / "artifacts/c-0001").exists()
        restored = json.loads((c.store.directory(state) / "artifacts.json").read_text())
        assert len(restored) == 1
        assert len((c.store.directory(state) / "calls.jsonl").read_text().splitlines()) == 1
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_junction_output_rejected_without_touching_victim(gateway_case, directory_alias):
    c = gateway_case
    state = await session(c)
    victim = c.paths.bridge_tmp / "victim"
    victim.mkdir(parents=True)
    saved = victim / "mask.tif"
    saved.write_bytes(b"untouched")
    from ddagent.ids import session_dir_id

    alias = c.paths.bridge_tmp / session_dir_id(state.run_id, state.task_id, state.attempt_id)
    directory_alias(alias, victim)
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["error"]["code"] == "E-16" and saved.read_bytes() == b"untouched"
        assert not c.store.artifacts[state.session]
    finally:
        await c.bridge.stop()
