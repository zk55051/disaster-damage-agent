"""Persisted scope, deadline and state tests, synthetic roots only."""

import asyncio
import json
from datetime import timedelta

import pytest

from ddagent.gateway.sessions import NewSession, SessionConflict, SessionStore
from ddagent.schemas.replay import RunIndexLine
from ddagent.schemas.session import InputRecord, Session
from ddagent.timeutil import parse_iso, utc_now_iso


async def create(case, **changes):
    return await case.store.create(NewSession(**{
        "run_id": "sessions", "task_id": "synthetic_0_task0", "group": "G2", **changes}))


@pytest.mark.anyio
async def test_receipts_deadline_and_persistence(gateway_case):
    c = gateway_case
    session, context = await create(c)
    assert session.profile == "bind" and session.next_step == 0
    assert (parse_iso(session.deadline_at) - parse_iso(session.created_at)).total_seconds() == 720
    records = [InputRecord.model_validate(r) for r in json.loads((c.store.directory(session) / "inputs.json").read_text())]
    assert {r.frame for r in records} == {"world:EPSG:32628", "world:EPSG:4326"}
    assert {r.file.width for r in records} == {64, None}
    pre = next(r for r in records if r.handle == "@in.pre_image.image_path")
    assert pre.declared.pixel_size_m == .3 and pre.file.transform is not None
    assert str(c.paths.data_public) not in json.dumps(context)
    assert "input_handles" not in context
    assert Session.model_validate_json((c.store.directory(session) / "session.json").read_text()) == session
    session.deadline_at = (parse_iso(utc_now_iso()) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    assert c.store.expire(session) and session.state == "expired"
    with pytest.raises(SessionConflict):
        c.store.transition(session, "open", "illegal")


@pytest.mark.anyio
async def test_concurrent_creation_attempts_and_recovery(gateway_case):
    c = gateway_case
    results = await asyncio.gather(create(c), create(c), return_exceptions=True)
    assert sum(isinstance(r, SessionConflict) for r in results) == 1
    session = next(r[0] for r in results if isinstance(r, tuple))
    before = (c.store.directory(session) / "session.json").read_bytes()
    with pytest.raises(SessionConflict):
        await create(c, attempt_id="a1")
    assert (c.store.directory(session) / "session.json").read_bytes() == before
    c.store.transition(session, "infra_aborted", "synthetic failure")
    second, _ = await create(c)
    assert second.attempt_id == "a2"
    c.store.transition(second, "infra_aborted", "second failure")
    with pytest.raises(SessionConflict):
        await create(c)
    another, _ = await create(c, task_id="synthetic_1_task0")
    restored = SessionStore(c.config, c.paths)
    restored.load()
    assert restored.get(another.session).state == "infra_aborted"
    assert restored.inputs[session.session] == c.store.inputs[session.session]


@pytest.mark.anyio
async def test_close_once_and_no_content_failure_retry(gateway_case):
    c = gateway_case
    session, _ = await create(c)
    await c.store.close(session.session, "done")
    assert session.state == "aborted"
    await c.store.close(session.session, "infra_aborted")
    lines = (c.paths.runs_root / session.run_id / "index.jsonl").read_text().splitlines()
    assert len(lines) == 1 and RunIndexLine.model_validate_json(lines[0]).state == "aborted"
    with pytest.raises(SessionConflict):
        await create(c)
    submitted, _ = await create(c, task_id="synthetic_1_task0")
    c.store.transition(submitted, "submitted", "synthetic")
    assert (await c.store.close(submitted.session, "done")).state == "closed"


@pytest.mark.anyio
@pytest.mark.parametrize("task_id", ["../x_task0", "a/b_task0", "C:evil_task0"])
async def test_ids_rejected_before_paths(gateway_case, task_id):
    with pytest.raises(ValueError):
        await create(gateway_case, task_id=task_id)


@pytest.mark.anyio
async def test_input_ref_escape_rejected(gateway_case):
    c = gateway_case
    path = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    task = json.loads(path.read_text())
    task["input_handles"]["@in.pre_image.image_path"]["rel_path"] = "../../secret.tif"
    path.write_text(json.dumps(task), encoding="utf-8")
    with pytest.raises(ValueError):
        await create(c)
    assert list(c.paths.runs_root.iterdir()) == []


@pytest.mark.anyio
async def test_test_gate_before_opening_manifest(gateway_case):
    c = gateway_case
    with pytest.raises(SessionConflict, match="preregistration"):
        await create(c, split="test")
    assert not (c.paths.public_tasks / "test").exists()

@pytest.mark.anyio
async def test_prereg_real_stage_gate_and_current_hashes(synthetic_project):
    import subprocess
    from pathlib import Path
    from types import SimpleNamespace

    from ddagent.config import load_gateway
    from ddagent.data.io import read_json
    from ddagent.data.roots import build_public_root
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.snapshot import project_paths

    root = synthetic_project
    config = load_gateway(root / "configs/gateway.yaml")
    config.paths_config = root / "configs/paths.yaml"
    paths = project_paths(root)
    paths.runs_root.mkdir()
    build_public_root(paths.data_full, paths.data_public)  # exclusively synthetic mini_data
    store = SessionStore(config, paths, project_root=root)
    first = freeze(root, stage=1)
    request = NewSession(run_id="frozen", task_id=first["stage1"]["test_task_ids"][0], group="G2", split="test")
    with pytest.raises(SessionConflict):
        await store.create(request)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Synthetic", "-c",
                    "user.email=synthetic@example.invalid", "commit", "-m", "synthetic stage1"],
                   check=True, capture_output=True)
    freeze(root, stage=2)
    state, _ = await store.create(request)
    assert state.state == "open"
    # The preregistration project is fabricated, while the running gateway and
    # DORA inference code live in this checkout. Record that actual environment.
    from ddagent.envsnap import EnvironmentCollector
    store.environment = EnvironmentCollector(SimpleNamespace(project_root=Path(__file__).resolve().parents[2],
        paths=paths, gateway=config), store.contracts)
    await store.close(state.session, "aborted")
    manifest = paths.public_tasks / "test" / (request.task_id + ".json")
    data = read_json(manifest)
    data["question"] += " changed"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SessionConflict, match="preregistration"):
        await store.create(request.model_copy(update={"run_id": "changed"}))


@pytest.mark.anyio
async def test_portable_ids_and_bridge_directory_collisions(gateway_case):
    c = gateway_case
    original = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    task = json.loads(original.read_text())
    for task_id in ("c_task0", "b__c_task0"):
        task["task_id"] = task_id
        (original.parent / (task_id + ".json")).write_text(json.dumps(task), encoding="utf-8")
    await c.store.create(NewSession(run_id="a__b", task_id="c_task0", group="G1"))
    with pytest.raises(SessionConflict, match="aliases"):
        await c.store.create(NewSession(run_id="a", task_id="b__c_task0", group="G1"))
    with pytest.raises(ValueError):
        await create(c, run_id="CON")


@pytest.mark.anyio
async def test_many_closes_share_one_run_index(gateway_case):
    c = gateway_case
    states = [(await create(c, task_id=f"synthetic_{i}_task0"))[0] for i in range(3)]
    await asyncio.gather(*(c.store.close(s.session, "aborted") for s in states))
    path = c.paths.runs_root / "sessions/index.jsonl"
    rows = [RunIndexLine.model_validate_json(row) for row in path.read_text().splitlines()]
    assert len(rows) == 3 and len({r.task_id for r in rows}) == 3


@pytest.mark.anyio
async def test_declared_crs_is_not_file_crs_and_png_frame(gateway_case):
    c = gateway_case
    manifest = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    task = json.loads(manifest.read_text())
    task["metadata"]["input_data"]["pre_image"]["spatial_coordinate_system"] = "EPSG:4326"
    task["input_handles"]["@in.post_image.image_path"]["rel_path"] = "post_opt.png"
    manifest.write_text(json.dumps(task), encoding="utf-8")
    state, _ = await create(c)
    records = {r.handle: r for r in c.store.inputs[state.session]}
    pre, post = records["@in.pre_image.image_path"], records["@in.post_image.image_path"]
    assert pre.declared.spatial_coordinate_system == "EPSG:4326" and pre.file.crs == "EPSG:32628"
    assert post.file.crs is None and post.frame == "pixel:@in.post_image.image_path"


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["inputs", "session", "publish", "after_publish"])
async def test_interrupted_creation_recovers_without_overwriting(gateway_case, monkeypatch, failure):
    from ddagent.ledger import store as disk

    c = gateway_case
    good, _ = await create(c)
    await c.store.close(good.session, "done")
    stable = {p: p.read_bytes() for p in c.store.directory(good).iterdir() if p.is_file()}
    index = (c.paths.runs_root / "sessions/index.jsonl").read_bytes()
    original_write, original_replace = disk.write_json, disk.replace

    def write(path, value):
        if path.name == {"inputs": "inputs.json", "session": "session.json"}.get(failure):
            raise OSError("synthetic creation write failure")
        return original_write(path, value)

    def replace(src, dst):
        if src.is_dir() and dst.name == "a1":
            if failure == "after_publish":
                original_replace(src, dst)
            if failure in {"publish", "after_publish"}:
                raise OSError("synthetic interrupted publish")
        return original_replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(disk, "write_json", write)
        patch.setattr(disk, "replace", replace)
        with pytest.raises(OSError):
            await create(c, task_id="synthetic_1_task0")
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    recovered, _ = await fresh.create(NewSession(run_id="sessions", task_id="synthetic_1_task0", group="G2"))
    assert recovered.attempt_id == ("a2" if failure == "after_publish" else "a1")
    assert all(p.read_bytes() == data for p, data in stable.items())
    assert (c.paths.runs_root / "sessions/index.jsonl").read_bytes() == index
    assert len(fresh.sessions) == (3 if failure == "after_publish" else 2)


@pytest.mark.anyio
async def test_legacy_half_directory_quarantined_but_committed_damage_rejected(gateway_case):
    c = gateway_case
    good, _ = await create(c)
    await c.store.close(good.session, "done")
    half = c.paths.runs_root / "sessions/synthetic_1_task0/a1"
    half.mkdir(parents=True)
    (half / "inputs.json").write_bytes((c.store.directory(good) / "inputs.json").read_bytes())
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    assert fresh.get(good.session) == good
    assert not half.exists()
    diagnostics = c.paths.runs_root / "_session_recovery/events.jsonl"
    rows = [json.loads(row) for row in diagnostics.read_text().splitlines()]
    assert rows[-1]["reason"] == "legacy_unpublished_creation"
    restored, _ = await fresh.create(NewSession(run_id="sessions", task_id="synthetic_1_task0", group="G2"))
    assert restored.attempt_id == "a1"
    (c.store.directory(good) / "session.json").write_text("broken", encoding="utf-8")
    with pytest.raises(ValueError):
        SessionStore(c.config, c.paths).load()


@pytest.mark.anyio
async def test_missing_session_with_call_evidence_is_not_discarded(gateway_case):
    c = gateway_case
    half = c.paths.runs_root / "sessions/synthetic_1_task0/a1"
    half.mkdir(parents=True)
    (half / "calls.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="committed"):
        SessionStore(c.config, c.paths).load()
    assert (half / "calls.jsonl").read_text() == "{}\n"


@pytest.mark.anyio
async def test_missing_session_with_committed_index_must_not_reuse_attempt(gateway_case):
    c = gateway_case
    state, _ = await create(c)
    await c.store.close(state.session, "done")
    directory = c.store.directory(state)
    index = c.paths.runs_root / "sessions/index.jsonl"
    original_index, original_inputs = index.read_bytes(), (directory / "inputs.json").read_bytes()
    (directory / "session.json").unlink()
    with pytest.raises(ValueError, match="committed"):
        SessionStore(c.config, c.paths).load()
    assert index.read_bytes() == original_index
    assert (directory / "inputs.json").read_bytes() == original_inputs
    assert directory.exists()
