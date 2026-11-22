"""Registry views share SessionStore state and lineage rejects unknown edges."""

import pytest

from ddagent.gateway.sessions import NewSession


@pytest.mark.anyio
async def test_registry_view_and_upstream(gateway_case):
    from ddagent.ledger.handles import HandleRegistry
    from ddagent.ledger.ledger import Ledger

    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="ledger", task_id="synthetic_0_task0", group="G2"))
    registry = HandleRegistry(c.store.inputs[state.session], c.store.artifacts[state.session])
    ledger = Ledger(registry)
    assert registry.get("@in.pre_image.image_path") is next(
        r for r in c.store.inputs[state.session] if r.handle == "@in.pre_image.image_path")
    with pytest.raises(ValueError, match="unknown"):
        ledger.upstream("@s9.mask_path")
    await c.bridge.start()
    try:
        obs = await c.executor.handle_call("seg_building_damage", {"session": state.session,
            "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
        assert obs["status"] == "ok"
        artifact = registry.get("@s0.mask_path")
        assert artifact.gsd_m == .3 and artifact.value_set == [0, 1, 2, 3]
        assert artifact.grid_source == "@in.pre_image.image_path" and artifact.frame == "world:EPSG:32628"
        assert {r.handle for r in ledger.upstream(artifact.handle)} == {
            "@in.pre_image.image_path", "@in.post_image.image_path"}
        with pytest.raises(ValueError, match="duplicate"):
            registry.register([artifact])
        artifact.inputs[0].handle = artifact.handle
        with pytest.raises(ValueError, match="cycle"):
            ledger.upstream(artifact.handle)
    finally:
        await c.bridge.stop()
