"""Per-session private binding reaches evidence and replay despite env caching."""

from pathlib import Path

import pytest

from ddagent.data.io import json_bytes, read_json
from ddagent.gateway.sessions import NewSession, SessionConflict
from ddagent.gateway.submission import submit
from ddagent.hashing import sha256_file_uncached
from ddagent.prereg.selection import identity


@pytest.mark.anyio
async def test_new_old_new_sessions_evidence_replay_and_a2_binding(gateway_case, monkeypatch):
    c = gateway_case
    root = c.paths.runs_root.parent
    c.store.project_root = root
    # The environment collector records the actual checkout; session binding
    # resolves against the synthetic project passed by the SessionStore.
    c.store.environment.store = type("EnvironmentSource", (), {
        "project_root": Path(__file__).resolve().parents[2], "paths": c.paths, "gateway": c.config})()
    monkeypatch.setenv("DDA_SIGNING_SECRET", "fabricated" * 8)
    old, new = root / "old.json", root / "new.json"
    old.write_bytes(json_bytes({"stage1_sha256": "a" * 64}))
    new.write_bytes(json_bytes({"version": "v2", "stage1_sha256": "a" * 64, "revision": {"reason": "fabricated"}}))
    for index, selected in enumerate((new, old, new)):
        state, _ = await c.store.create(NewSession(run_id=f"bound-{index}", task_id="synthetic_0_task0",
            group="G1", preregistration=selected.name, preregistration_sha256=sha256_file_uncached(selected)))
        submit(c.store, state, {"area": None}, {"area": "reason:fabricated"}, submitted_by="fallback")
        await c.store.close(state.session, "done")
        directory = c.store.directory(state)
        expected = sha256_file_uncached(selected)
        assert read_json(directory / "evidence/bundle.json")["env"]["preregistration_sha256"] == expected
        assert read_json(directory / "replay_record.json")["env"]["preregistration_sha256"] == expected
    state, _ = await c.store.create(NewSession(run_id="retry-version", task_id="synthetic_0_task0", group="G1",
        preregistration=new.name, preregistration_sha256=sha256_file_uncached(new)))
    await c.store.close(state.session, "infra_aborted")
    with pytest.raises(SessionConflict, match="registration"):
        await c.store.create(NewSession(run_id="retry-version", task_id="synthetic_0_task0", group="G1", preregistration=old.name))
    retry, _ = await c.store.create(NewSession(run_id="retry-version", task_id="synthetic_0_task0", group="G1", preregistration=new.name))
    assert retry.attempt_id == "a2"
    assert read_json(c.store.directory(retry) / "preregistration_binding.json") == identity(root, new)
    with pytest.raises(SessionConflict, match="registration"):
        await c.store.create(NewSession(run_id="retry-version", task_id="synthetic_1_task0", group="G1", preregistration=old.name))
