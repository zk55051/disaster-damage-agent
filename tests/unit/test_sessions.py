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
