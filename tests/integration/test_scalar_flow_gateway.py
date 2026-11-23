"""G3 accepts proven scalar chains and records the same shadow violations in G1."""

import json
import math

import pytest

from ddagent.eval.strict import evidence_metrics
from ddagent.gateway.evidence import scope_of
from ddagent.gateway.sessions import NewSession, SessionStore
from ddagent.guards.answer import AnswerLedger, check_answer
from ddagent.ledger.handles import HandleRegistry
from tests.helpers.scalar_flow import area, setup

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def synthetic_signing(monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "synthetic-scalar-signing-" * 2)


async def test_multilevel_scalar_chain_survives_submission_evidence_and_close(gateway_case):
    c = setup(gateway_case)
    state, context = await c.store.create(NewSession(run_id="scalar-flow", task_id="synthetic_0_task0", group="G3"))
    assert context["metadata"]["scalar_constants"]["depth"]["role"] == "depth_m"
    await c.bridge.start()
    try:
        measured = await area(c, state)
        volume = await c.executor.handle_call("calc_volume", {"session": state.session,
            "area_m2": "@s1.area_m2", "depth_m": "@public.depth"})
        assert volume["status"] == "ok" and volume["result"]["volume_m3"] == measured * 1.25
        trips = await c.executor.handle_call("logi_truck_trips", {"session": state.session,
            "volume_m3": "@s2.volume_m3", "capacity_m3": "@public.capacity"})
        value = math.ceil(measured * 1.25 / 4.)
        assert trips["status"] == "ok" and trips["result"]["trips_required"] == value
        answer, refs = {"trips": value}, {"trips": "@s3.trips_required"}
        ledger = AnswerLedger(HandleRegistry(c.store.inputs[state.session], c.store.artifacts[state.session]),
                              c.contracts.tools, scope_of(state), context["metadata"])
        metrics = evidence_metrics(answer, refs, {"trips": "scalar_count"}, ledger, c.store.calls[state.session], [])
        assert metrics["evidence_completion"]["value"] == 1.
        submitted = await c.executor.handle_call("task_submit_answer", {"session": state.session, "answer": answer, "evidence": refs})
        assert submitted["result"]["verdict"] == "accepted", submitted
        bundle = json.loads((c.store.directory(state) / "evidence/bundle.json").read_text(encoding="utf-8"))
        assert bundle["overlays"] and bundle["scalar_constants"]["depth"]["value"] == 1.25
        assert bundle["calls"][2]["scalar_bindings"][0]["source"] == "@s1.area_m2"
        await c.store.close(state.session, "done")
        replay = json.loads((c.store.directory(state) / "replay_record.json").read_text(encoding="utf-8"))
        assert replay["final"]["verdict"] == "accepted"
        assert replay["env"]["contracts_sha256"] == c.contracts.contracts_sha256
        recovered = SessionStore(c.config, c.paths)
        recovered.load()
        saved = recovered.get(state.session)
        restored = AnswerLedger(HandleRegistry(recovered.inputs[state.session], recovered.artifacts[state.session]),
                               c.contracts.tools, scope_of(saved), recovered.task(saved).metadata)
        assert not check_answer(answer, refs, {"trips": "scalar_count"}, restored, recovered.calls[state.session]).violations
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group,verdict", [("G1", "accepted"), ("G3", "rejected")])
async def test_literal_equal_to_stat_does_not_establish_scalar_chain(gateway_case, group, verdict):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="literal-source", task_id="synthetic_0_task0", group=group))
    await c.bridge.start()
    try:
        measured = await area(c, state)
        output = await c.executor.handle_call("calc_volume", {"session": state.session,
            "area_m2": measured, "depth_m": "@public.depth"})
        assert output["status"] == "ok"
        c.store.tasks[state.session].answer_fields = {"x": "scalar_continuous"}
        submitted = await c.executor.handle_call("task_submit_answer", {"session": state.session,
            "answer": {"x": measured * 1.25}, "evidence": {"x": "@s2.volume_m3"}})
        assert submitted["result"]["verdict"] == verdict
        receipt = c.store.submits[state.session][-1]
        assert any(e.check == "A2" for e in (receipt.shadow_events if group == "G1" else receipt.events))
        assert state.answer_retries_left == (2 if group == "G1" else 1)
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group", ["G1", "G2", "G3"])
async def test_wrong_role_and_future_reference_rejected_before_native_execution(gateway_case, group):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="scope-scalar", task_id="synthetic_0_task0", group=group))
    await c.bridge.start()
    try:
        await area(c, state)
        for source, depth in [("@s99.area_m2", "@public.depth"), ("@s1.area_m2", "@public.capacity")]:
            result = await c.executor.handle_call("calc_volume", {"session": state.session,
                "area_m2": source, "depth_m": depth})
            assert result["status"] == "rejected" and result["error"]["code"] == "E-05"
            assert not c.store.calls[state.session][-1].executed
    finally:
        await c.bridge.stop()


async def test_equal_values_with_distinct_sources_do_not_share_idempotent_result(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="source-idempotency", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        measured = await area(c, state)
        literal = {"area_m2": measured, "depth_m": "@public.depth"}
        explicit = {"area_m2": "@s1.area_m2", "depth_m": "@public.depth"}
        for args in (literal, explicit, explicit):
            assert (await c.executor.handle_call("calc_volume", {"session": state.session, **args}))["status"] == "ok"
        first, second, repeated = c.store.calls[state.session][2:]
        assert first.status == second.status == "SUCCEEDED" and repeated.status == "REPLAYED"
        assert first.idempotency_key != second.idempotency_key and repeated.idempotent_of == second.call_id
        assert second.bindings[0].source == "@s1.area_m2"
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("group,status", [("G1", "ok"), ("G3", "rejected")])
async def test_bound_capacity_still_uses_shared_numeric_precondition(gateway_case, group, status):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="bound-capacity", task_id="synthetic_0_task0", group=group))
    c.store.task(state).metadata["scalar_constants"]["capacity"]["value"] = 0
    await c.bridge.start()
    try:
        await area(c, state)
        assert (await c.executor.handle_call("calc_volume", {"session": state.session,
            "area_m2": "@s1.area_m2", "depth_m": "@public.depth"}))["status"] == "ok"
        result = await c.executor.handle_call("logi_truck_trips", {"session": state.session,
            "volume_m3": "@s2.volume_m3", "capacity_m3": "@public.capacity"})
        assert result["status"] == status
        record = c.store.calls[state.session][-1]
        events = record.shadow_events if group == "G1" else record.guard_events
        assert any(e.check == "P8" and e.code == "E-15" for e in events)
        assert record.executed == (group == "G1")
    finally:
        await c.bridge.stop()


async def test_perception_cache_retains_full_scalar_answer_provenance(gateway_case):
    c = setup(gateway_case)
    (c.paths.data_public / "checkpoints/seg_building_damage.safetensors").write_bytes(b"fabricated scalar cache checkpoint")
    await c.bridge.start()
    try:
        first, _ = await c.store.create(NewSession(run_id="cached-scalar-a", task_id="synthetic_0_task0", group="G3"))
        await area(c, first)
        assert not c.store.calls[first.session][0].metrics.cache_hit
        await c.store.close(first.session, "aborted")
        second, context = await c.store.create(NewSession(run_id="cached-scalar-b", task_id="synthetic_0_task0", group="G3"))
        measured = await area(c, second)
        cached = c.store.calls[second.session][0]
        assert cached.metrics.cache_hit and not cached.executed
        result = await c.executor.handle_call("calc_volume", {"session": second.session,
            "area_m2": "@s1.area_m2", "depth_m": "@public.depth"})
        assert result["status"] == "ok"
        ledger = AnswerLedger(HandleRegistry(c.store.inputs[second.session], c.store.artifacts[second.session]),
                              c.contracts.tools, scope_of(second), context["metadata"])
        assert not check_answer({"x": measured * 1.25}, {"x": "@s2.volume_m3"},
                                {"x": "scalar_continuous"}, ledger, c.store.calls[second.session]).violations
    finally:
        await c.bridge.stop()
