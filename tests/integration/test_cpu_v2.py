"""Expanded scalar tools pass through guards and durable synthetic sessions."""

import json

import pytest

from ddagent.gateway.sessions import NewSession
from ddagent.schemas.calls import ToolCallRecord
from tests.helpers.cpu_v2 import cases, configure

pytestmark = pytest.mark.anyio


async def test_legacy_contract_does_not_expose_new_fake_bridge_capabilities(gateway_case):
    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="legacy-surface", task_id="synthetic_0_task0", group="G2"))
    result = await c.executor.handle_call("calc_add", {"session": state.session, "a": 1, "b": 2})
    assert result["status"] == "rejected" and result["error"]["code"] == "E-01"
    assert not c.store.calls[state.session][0].executed
    assert len(c.contracts.tools) == 8 and "calc.add" not in c.contracts.tools


async def test_expanded_scalar_sequence_persists_every_result_and_replays(gateway_case):
    c = configure(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="cpu-v2", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        for row in cases()["cases"]:
            result = await c.executor.handle_call(row["tool"].replace(".", "_"), {"session": state.session, **row["args"]})
            assert result["status"] == "ok" and result["result"][row["key"]] == row["value"]
            assert not result["artifacts"]
        repeated = cases()["cases"][0]
        result = await c.executor.handle_call("calc_add", {"session": state.session, **repeated["args"]})
        assert result["status"] == "ok" and c.store.calls[state.session][-1].status == "REPLAYED"
        rows = [ToolCallRecord.model_validate_json(line) for line in
                (c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        assert len(rows) == 8 and sum(r.executed for r in rows) == 7
        assert not c.store.artifacts[state.session]
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group,capacity,status", [("G1", 0, "ok"), ("G1", -1, "ok"),
    ("G2", 0, "rejected"), ("G2", -1, "rejected"), ("G2", .5, "ok")])
async def test_transport_capacity_precondition_keeps_shadow_and_enforce_distinct(gateway_case, group, capacity, status):
    c = configure(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="capacity", task_id="synthetic_0_task0", group=group))
    await c.bridge.start()
    try:
        result = await c.executor.handle_call("logi_truck_trips", {"session": state.session,
            "volume_m3": 10, "capacity_m3": capacity})
        record = c.store.calls[state.session][0]
        assert result["status"] == status
        if status == "rejected":
            assert result["error"]["code"] == "E-15" and not record.executed
        elif capacity <= 0:
            assert result["result"]["trips_required"] == 0 and record.executed
            assert any(e.check == "P8" and not e.enforced for e in record.shadow_events)
        else:
            assert result["result"]["trips_required"] == 20
    finally:
        await c.bridge.stop()


async def test_arithmetic_overflow_is_a_recorded_tool_failure_not_storage_abort(gateway_case):
    c = configure(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="overflow", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        result = await c.executor.handle_call("calc_mul", {"session": state.session, "a": 1e308, "b": 1e308})
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        record = c.store.calls[state.session][0]
        assert record.status == "FAILED" and record.executed and record.raw_output is None
        assert any(e.check == "Q1" for e in record.guard_events)
        assert state.state == "open" and not record.outputs
        assert "Infinity" not in (c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8")
        next_result = await c.executor.handle_call("calc_add", {"session": state.session, "a": 1, "b": 2})
        assert next_result["status"] == "ok" and next_result["result"]["sum"] == 3
        assert len([json.loads(line) for line in (c.store.directory(state) / "calls.jsonl").read_text().splitlines()]) == 2
    finally:
        await c.bridge.stop()
