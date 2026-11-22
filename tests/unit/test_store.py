"""Closed-file multi-output transactions."""

from pathlib import Path

import pytest

from ddagent.ledger import store


def test_commit_batch_rolls_back_on_second_failure(tmp_path, monkeypatch):
    sources = [tmp_path / name for name in ("a.json", "b.json")]
    for source in sources:
        source.write_bytes(b"synthetic")
    original = store.replace

    def fail(src, dst):
        if Path(src) == sources[1]:
            raise OSError("synthetic second move failure")
        original(src, dst)
    monkeypatch.setattr(store, "replace", fail)
    with pytest.raises(store.CommitError, match="second move"):
        store.commit_outputs(tmp_path, "c-0000", sources)
    assert not (tmp_path / "artifacts/c-0000").exists()
    assert sources[0].read_bytes() == sources[1].read_bytes() == b"synthetic"


def test_commit_retries_closed_files_and_refuses_overwrite(tmp_path, monkeypatch):
    src = tmp_path / "source.json"
    src.write_bytes(b"synthetic")
    replace = store.os.replace
    calls, sleeps = [], []

    def transient(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("synthetic lock")
        replace(a, b)
    monkeypatch.setattr(store.os, "replace", transient)
    monkeypatch.setattr(store.time, "sleep", sleeps.append)
    result = store.commit_outputs(tmp_path, "c-0000", [src])
    assert result[0].read_bytes() == b"synthetic" and sleeps == [.2, .2]
    src.write_bytes(b"next")
    with pytest.raises(store.CommitError):
        store.commit_outputs(tmp_path, "c-0000", [src])
    assert result[0].read_bytes() == b"synthetic" and src.read_bytes() == b"next"


@pytest.mark.anyio
async def test_receipt_failure_after_batch_move_cleans_every_target(gateway_case, monkeypatch):
    from ddagent.gateway.sessions import NewSession
    from ddagent.guards.post import PostResult
    from ddagent.ledger import handles

    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="store", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        await c.executor.handle_call("seg_building_damage", {"session": state.session,
            "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
        prototype = c.store.artifacts[state.session]["@s0.mask_path"]
        records = []
        for name in ("a.tif", "b.tif"):
            source = c.paths.bridge_tmp / name
            source.write_bytes(Path(prototype.path).read_bytes())
            records.append(prototype.model_copy(update={"path": str(source)}))
        def fail(path):
            raise OSError("synthetic receipt SHA failure after file commit")
        monkeypatch.setattr(handles, "sha256_file", fail)
        with pytest.raises(OSError):
            handles.commit_outputs(c.store.directory(state), 9, PostResult("ok", artifacts=records))
        assert not (c.store.directory(state) / "artifacts/c-0009").exists()
        assert Path(prototype.path).is_file()
    finally:
        await c.bridge.stop()
