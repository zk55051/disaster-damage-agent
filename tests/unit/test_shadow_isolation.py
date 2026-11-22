"""Shadow has identical diagnostics and no changes to args, bindings or observations."""

import copy

import pytest

from ddagent.config import load_gateway
from ddagent.gateway.sessions import NewSession
from ddagent.guards.events import guard_event, rejection_error
from ddagent.guards.pre import run_pre_guard
from ddagent.guards.profiles import ALWAYS_ENFORCE, PRE_CHECKS, Profile, load_profile
from ddagent.schemas.calls import Observation

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}


@pytest.mark.parametrize("name,args,check", [
    ("ras.area", {"mask_path": "@s0.mask_path", "classes": [3], "pixel_size_m": .8}, "P6"),
    ("ras.area", {"mask_path": "@s0.mask_path", "classes": [3, 3], "pixel_size_m": .3}, "P5"),
    ("ras.area", {"mask_path": "@s0.mask_path", "classes": [4], "pixel_size_m": .3}, "P5"),
    ("calc.div", {"a": 2, "b": 0}, "P8"),
    ("vec.connected_components", {"vector_path": "@s0.mask_path"}, "P4"),
])
def test_base_shadow_matches_bind_diagnostics(pre_case, name, args, check):
    ctx = pre_case.context(name, args)
    original = copy.deepcopy(ctx)
    base = run_pre_guard(ctx, Profile(frozenset(), PRE_CHECKS, "shadow"))
    bind = run_pre_guard(ctx, Profile(PRE_CHECKS, frozenset(), "shadow"))
    assert [(e.check, e.code, e.action) for e in base.shadow_events] == [
        (e.check, e.code, e.action) for e in bind.guard_events]
    assert all(not e.enforced for e in base.shadow_events) and all(e.enforced for e in bind.guard_events)
    assert base.bindings == [] and base.error is None and base.shadow_events[0].check == check
    assert ctx.args == original.args and ctx.registry.artifacts == original.registry.artifacts
    assert {k: v for k, v in base.resolved_args.items() if k not in ctx.records} == {
        k: v for k, v in args.items() if k not in ctx.records}


@pytest.mark.anyio
async def test_base_observation_matches_raw_tool_and_bind_has_typed_notes(gateway_case):
    c = gateway_case
    states = [(await c.store.create(NewSession(run_id="shadow", task_id=f"synthetic_{i}_task0", group=group)))[0]
              for i, group in enumerate(("G1", "G2"))]
    await c.bridge.start()
    try:
        for state in states:
            assert (await c.executor.handle_call("seg_building_damage", {"session": state.session, **SEG}))["status"] == "ok"
        results = [await c.executor.handle_call("ras_area", {"session": s.session, "mask_path": "@s0.mask_path",
                   "pixel_size_m": .8, "classes": [3]}) for s in states]
        base, bind = [c.store.calls[s.session][-1] for s in states]
        assert base.resolved_args["pixel_size_m"] == .8 and base.bindings == []
        assert bind.resolved_args["pixel_size_m"] == .3 and len(bind.bindings) == 1
        assert [(e.check, e.code) for e in base.shadow_events] == [(e.check, e.code) for e in bind.guard_events]
        assert results[0]["notes"] == []
        assert results[0]["result"]["area_m2"] == pytest.approx(base.raw_output["pixel_count"] * .8**2)
        assert results[1]["result"]["area_m2"] == pytest.approx(bind.raw_output["pixel_count"] * .3**2)
        note = Observation.model_validate(results[1]).notes[0]
        assert note.check == "P6" and note.action == "rewrite" and ".8" in note.message
        assert ".3" in note.message and note.enforced
        assert base.observation == results[0] and bind.observation == results[1]
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("profile_name,answer", [("base", "shadow"), ("bind", "shadow"),
                                                ("full", "enforce"), ("replay", "off")])
def test_profile_matrix_and_internal_only_raw_capability(profile_name, answer):
    from pathlib import Path

    config = load_gateway(Path(__file__).resolve().parents[2] / "configs/gateway.example.yaml")
    profile = load_profile(config, profile_name)
    assert profile.answer == answer and not profile.allow_raw_paths
    assert all(profile.enforces(check) for check in ALWAYS_ENFORCE)
    assert profile.enforces("P6") == (profile_name in {"bind", "full"})
    internal = load_profile(config, profile_name, internal_replay=True)
    assert internal.allow_raw_paths == (profile_name == "replay")
    getattr(config.profiles, profile_name).allow_raw_paths = True
    assert not load_profile(config, profile_name).allow_raw_paths


@pytest.mark.parametrize("enforce,shadow", [({"P2"}, {"P2", *PRE_CHECKS}), (set(), {"P2"}),
                                           (PRE_CHECKS, {"S0"}), (PRE_CHECKS, {"P1"})])
def test_invalid_profile_is_not_silently_accepted(enforce, shadow):
    with pytest.raises(ValueError):
        Profile(frozenset(enforce), frozenset(shadow), "off")


def test_event_defaults_conditional_sources_and_retryability():
    event = guard_event("P8", "E-15", "reject", "numeric precondition")
    assert rejection_error(event).retryable and event.source == "model"
    for check, source, retryable in [("P6", "data", False), ("P7", "model", True)]:
        error = rejection_error(guard_event(check, "E-04", "reject", "no source or incompatible frame", source=source))
        assert error.retryable == retryable and error.source == source
    with pytest.raises(ValueError):
        guard_event("P2", "E-13", "reject", "needs source")
    assert "retryable" not in guard_event("P6", "E-03", "rewrite", "bound").model_dump()
