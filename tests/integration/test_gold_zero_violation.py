"""Synthetic-only R-gold gate, not a claim about any real development task."""

import json
from pathlib import Path

import pytest

from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession


@pytest.mark.anyio
@pytest.mark.parametrize("trace_index", [0, 1])
async def test_synthetic_correct_replay_has_zero_shadow_events(gateway_case, trace_index):
    c = gateway_case
    fixture = Path(__file__).resolve().parents[1] / "fixtures/mini_dora/preguard_replay.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    assert data["synthetic"]
    trace = data["traces"][trace_index]
    if trace["modality"] == "sar":
        manifest = c.paths.public_tasks / "dev/synthetic_0_task0.json"
        task = json.loads(manifest.read_text(encoding="utf-8"))
        task["metadata"]["input_data"]["post_image"]["modality"] = "sar"
        task["input_handles"]["@in.post_image.image_path"]["rel_path"] = "post_sar.tif"
        manifest.write_text(json.dumps(task), encoding="utf-8")
    state, _ = await c.store.create(NewSession(run_id="replay", task_id="synthetic_0_task0", group="RGOLD", client="rgold"))
    executor = Executor(c.config, c.contracts, c.store, c.bridge, internal_replay=True)
    await c.bridge.start()
    try:
        for step in trace["calls"]:
            args = {name: str(c.paths.data_public / "images" / value)
                    if isinstance(value, str) and value.endswith(".tif") else value
                    for name, value in step["args"].items()}  # Only strings that name the two fabricated input files.
            obs = await executor.handle_call(step["tool"], {"session": state.session, **args})
            assert obs["status"] == "ok", obs
            assert obs["notes"] == []
        records = c.store.calls[state.session]
        assert len(records) == len(trace["calls"])
        assert all(r.status == "SUCCEEDED" and r.executed and r.shadow_events == [] for r in records)
        assert all(r.bindings == [] for r in records)
        for artifact in c.store.artifacts[state.session].values():
            assert artifact.gsd_m == .3 and artifact.grid_source == "@in.pre_image.image_path"
        assert c.store.artifacts[state.session]["@s2.vector_path"].frame == (
            "pixel:@in.pre_image.image_path" if trace_index else "world:EPSG:32628")
    finally:
        await c.bridge.stop()
