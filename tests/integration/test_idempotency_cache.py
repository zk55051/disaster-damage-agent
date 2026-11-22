"""Successful-call replay and perception cache: synthetic checkpoint bytes only."""

import json
from pathlib import Path

import pytest

from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import NewSession
from ddagent.hashing import canonical_json, sha256_text
from ddagent.ledger import store as disk

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}


async def create(c, index):
    return (await c.store.create(NewSession(run_id="cache", task_id=f"synthetic_{index}_task0", group="G2")))[0]


async def call(c, state, **args):
    return await c.executor.handle_call("seg_building_damage", {"session": state.session, **(args or SEG)})


def synthetic_checkpoint(c):
    path = c.paths.data_public / "checkpoints/seg_building_damage.safetensors"
    path.write_bytes(b"explicitly fabricated checkpoint; no model can load this")
    return path


@pytest.mark.anyio
async def test_same_session_replay_and_cross_session_cache(gateway_case, monkeypatch):
    c = gateway_case
    synthetic_checkpoint(c)
    states = [await create(c, i) for i in range(2)]
    await c.bridge.start()
    count = 0
    original = c.bridge.call

    async def tracked(*args, **kwargs):
        nonlocal count
        count += 1
        return await original(*args, **kwargs)
    monkeypatch.setattr(c.bridge, "call", tracked)
    try:
        first = await call(c, states[0])
        duplicate = await call(c, states[0])
        assert duplicate == first
        replay = c.store.calls[states[0].session][-1]
        assert replay.status == "REPLAYED" and replay.idempotent_of == "c-0000" and not replay.executed
        assert replay.outputs == [] and replay.observation == first
        assert replay.idempotency_key == sha256_text(canonical_json({"session": states[0].session,
            "tool": "seg.building_damage", "resolved_args": c.store.calls[states[0].session][0].resolved_args}))
        second = await call(c, states[1])
        assert second["status"] == "ok" and second["step"] == 0 and count == 1
        cached = c.store.calls[states[1].session][-1]
        assert cached.status == "SUCCEEDED" and not cached.executed and cached.metrics.cache_hit
        assert cached.resolved_args is None and cached.cache_key
        a, b = [c.store.artifacts[s.session]["@s0.mask_path"] for s in states]
        assert a.sha256 == b.sha256 and a.path != b.path and b.cache.hit
        assert states[0].session not in json.dumps(second)
        assert str(c.store.directory(states[0])) not in json.dumps(cached.raw_output)
        assert json.loads((c.store.directory(states[1]) / "ledger.json").read_text())[0]["handle"] == b.handle
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("tamper", ["file", "receipt", "path"])
async def test_cache_tamper_is_failure_not_new_baseline(gateway_case, tamper):
    c = gateway_case
    synthetic_checkpoint(c)
    first, second = await create(c, 0), await create(c, 1)
    await c.bridge.start()
    try:
        assert (await call(c, first))["status"] == "ok"
        key = c.store.calls[first.session][0].cache_key
        assert key
        entry = c.paths.cache_root / key
        receipt_path = entry / "receipt.json"
        receipt = json.loads(receipt_path.read_text())
        output = receipt["files"]["mask_path"]
        if tamper == "file":
            path = entry / output["filename"]
            path.write_bytes(path.read_bytes()[:-10] + b"corruption")
        elif tamper == "receipt":
            receipt["raw"]["classes"]["7"] = "fabricated"
            receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        else:
            output["filename"] = "../outside.tif"
            receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        result = await call(c, second)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert not c.store.calls[second.session][0].executed
        assert not c.store.artifacts[second.session]
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_checkpoint_missing_disables_cache_but_not_idempotency(gateway_case):
    c = gateway_case
    first, second = await create(c, 0), await create(c, 1)
    await c.bridge.start()
    try:
        a = await call(c, first)
        assert await call(c, first) == a
        assert (await call(c, second))["status"] == "ok"
        assert c.store.calls[first.session][0].cache_key is None
        assert c.store.calls[second.session][0].executed
        assert not c.paths.cache_root.exists() or not list(c.paths.cache_root.iterdir())
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_key_checkpoint_patch_input_and_args(gateway_case):
    from ddagent.gateway.cache import PerceptionCache

    c = gateway_case
    checkpoint = synthetic_checkpoint(c)
    state = await create(c, 0)
    args = {name: r.abs_path for name, r in zip(
        ("post_image_path", "pre_image_path"), c.store.inputs[state.session][0:2], strict=True)}
    cache = PerceptionCache(c.paths, c.contracts)
    first = cache.key("seg.building_damage", args)
    checkpoint.write_bytes(b"another fabricated checkpoint")
    assert cache.key("seg.building_damage", args) != first
    cache.inference_patch = "batch1"
    changed = cache.key("seg.building_damage", args)
    cache.inference_patch = "none"
    assert changed != cache.key("seg.building_damage", args)
    altered = {**args, "synthetic_nonpath": 1}
    assert cache.key("seg.building_damage", altered) != cache.key("seg.building_damage", args)
    Path(args["post_image_path"]).write_bytes(b"different synthetic input bytes")
    assert cache.key("seg.building_damage", args) != cache.key("seg.building_damage", {**args,
        "post_image_path": args["pre_image_path"]})


@pytest.mark.anyio
async def test_no_cache_or_idempotent_success_when_audit_fails(gateway_case, monkeypatch):
    c = gateway_case
    synthetic_checkpoint(c)
    first, second = await create(c, 0), await create(c, 1)
    await c.bridge.start()
    original = disk.append_jsonl
    try:
        def fail(*args):
            raise OSError("synthetic audit failure")
        monkeypatch.setattr(disk, "append_jsonl", fail)
        assert (await call(c, first))["error"]["code"] == "E-16"
        monkeypatch.setattr(disk, "append_jsonl", original)
        result = await call(c, second)
        assert result["status"] == "ok" and c.store.calls[second.session][-1].executed
        # Recovery of the older failed publisher must preserve a newer session's
        # committed directory at the same content key.
        from ddagent.gateway.sessions import SessionStore
        key = c.store.calls[second.session][-1].cache_key
        fresh = SessionStore(c.config, c.paths)
        fresh.load()
        assert (c.paths.cache_root / key).is_dir() and fresh.artifacts[second.session]
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_restart_index_copy_fallback_and_no_gpu_service_on_hit(gateway_case, monkeypatch):
    from ddagent.gateway import cache as module

    c = gateway_case
    synthetic_checkpoint(c)
    first, second = await create(c, 0), await create(c, 1)
    await c.bridge.start()
    try:
        assert (await call(c, first))["status"] == "ok"
        c.executor = Executor(c.config, c.contracts, c.store, c.bridge)
        c.executor.cache.load_index()

        def no_link(*args):
            raise OSError("synthetic cross-device hardlink failure")
        def no_service(*args):
            raise AssertionError("cache must not initialize GPU service")
        monkeypatch.setattr(module.os, "link", no_link)
        monkeypatch.setattr(c.bridge, "service", no_service)
        assert (await call(c, second))["status"] == "ok"
        assert c.store.calls[second.session][-1].metrics.cache_hit
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("when", ["before", "after"])
async def test_cache_publish_failure_rolls_back_success_and_files(gateway_case, monkeypatch, when):
    from ddagent.gateway import cache as module

    c = gateway_case
    synthetic_checkpoint(c)
    state = await create(c, 0)
    original_replace, original_sha = disk.replace, module.fresh_sha

    def replace(src, dst):
        if src.is_dir() and src.name.startswith("_pending-") and when == "before":
            raise OSError("synthetic cache publish failure")
        original_replace(src, dst)

    def sha(path):
        if when == "after" and path.name == "receipt.json" and len(path.parent.name) == 64:
            raise OSError("synthetic failure after cache rename")
        return original_sha(path)
    monkeypatch.setattr(disk, "replace", replace)
    monkeypatch.setattr(module, "fresh_sha", sha)
    await c.bridge.start()
    try:
        result = await call(c, state)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert not c.store.artifacts[state.session]
        assert not list(c.paths.cache_root.glob("[0-9a-f]" * 64))
        assert not (c.store.directory(state) / "artifacts/c-0000").exists()
        calls = c.store.directory(state) / "calls.jsonl"
        assert not calls.exists() or all(json.loads(row)["status"] != "SUCCEEDED" for row in calls.read_text().splitlines())
        assert c.store.calls[state.session][-1].status == "FAILED"
        assert c.store.calls[state.session][-1].observation == result
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_rejected_and_failed_calls_do_not_replay(gateway_case):
    c = gateway_case
    state = await create(c, 0)
    await c.bridge.start()
    try:
        c.bridge.fault = {"stub": "synthetic failure"}
        assert (await call(c, state))["error"]["code"] == "E-06"
        c.bridge.fault = None
        assert (await call(c, state))["status"] == "ok"
        assert c.store.calls[state.session][-1].executed
        for _ in range(2):
            bad = await c.executor.handle_call("calc_div", {"session": state.session, "a": True, "b": 2})
            assert bad["error"]["code"] == "E-01"
            assert c.store.calls[state.session][-1].idempotency_key is None
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_bound_resolved_parameters_determine_idempotency(gateway_case):
    c = gateway_case
    state = await create(c, 0)
    await c.bridge.start()
    try:
        await call(c, state)
        args = {"session": state.session, "mask_path": "@s0.mask_path", "classes": [3]}
        first = await c.executor.handle_call("ras_area", {**args, "pixel_size_m": .8})
        second = await c.executor.handle_call("ras_area", {**args, "pixel_size_m": -1})
        assert first == second and first["status"] == "ok"
        assert c.store.calls[state.session][-1].status == "REPLAYED"
        record = c.store.calls[state.session][1]
        assert record.resolved_args["pixel_size_m"] == .3
        assert record.bindings[0].llm_value == .8 and record.bindings[0].bound_value == .3
        assert c.store.calls[state.session][-1].bindings[0].llm_value == -1
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_startup_quarantines_partial_corrupt_cache_and_preserves_good(gateway_case):
    c = gateway_case
    synthetic_checkpoint(c)
    state = await create(c, 0)
    await c.bridge.start()
    try:
        assert (await call(c, state))["status"] == "ok"
        key = c.store.calls[state.session][0].cache_key
        good = {p.name: p.read_bytes() for p in (c.paths.cache_root / key).iterdir()}
        for name in ("a" * 64, "_pending-synthetic"):
            broken = c.paths.cache_root / name
            broken.mkdir()
            (broken / "receipt.json").write_text("{", encoding="utf-8")
        c.executor.cache.load_index()
        assert set(c.executor.cache.index) == {key}
        assert all((c.paths.cache_root / key / name).read_bytes() == value for name, value in good.items())
        assert len((c.paths.cache_root / "_quarantine/events.jsonl").read_text().splitlines()) == 2
        c.executor.cache.load_index()
        assert set(c.executor.cache.index) == {key}
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_cache_metadata_modified_before_restart_is_rechecked(gateway_case):
    c = gateway_case
    synthetic_checkpoint(c)
    a, b = await create(c, 0), await create(c, 1)
    await c.bridge.start()
    try:
        await call(c, a)
        key = c.store.calls[a.session][0].cache_key
        path = c.paths.cache_root / key / "receipt.json"
        receipt = json.loads(path.read_text())
        receipt["files"]["mask_path"]["metadata"]["shape"] = [1, 1]
        path.write_text(json.dumps(receipt), encoding="utf-8")
        c.executor = Executor(c.config, c.contracts, c.store, c.bridge)
        c.executor.cache.load_index()
        result = await call(c, b)
        assert result["error"]["code"] == "E-16" and not c.store.artifacts[b.session]
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_changed_input_receipt_cannot_replay_old_success(gateway_case):
    import os

    c = gateway_case
    state = await create(c, 0)
    await c.bridge.start()
    try:
        assert (await call(c, state))["status"] == "ok"
        record = next(r for r in c.store.inputs[state.session] if r.handle == "@in.pre_image.image_path")
        path = Path(record.abs_path)
        stat = path.stat()
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(data)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        result = await call(c, state)
        assert result["error"]["code"] == "E-05"
        assert c.store.calls[state.session][-1].status == "REJECTED"
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_cache_new_call_gets_new_scoped_handle_and_failed_q5_cleans(gateway_case, monkeypatch):
    c = gateway_case
    synthetic_checkpoint(c)
    first, second = await create(c, 0), await create(c, 1)
    await c.bridge.start()
    try:
        await call(c, first)
        await c.executor.handle_call("meta_inspect_scene", {"session": second.session})
        result = await call(c, second)
        assert result["status"] == "ok" and result["result"]["mask_path"] == "@s1.mask_path"
        assert c.store.artifacts[second.session]["@s1.mask_path"].producer.step_idx == 1
        third = await create(c, 2)
        original = disk.replace
        def fail_q5(source, target):
            if target.parent.name == "c-0000":
                raise OSError("synthetic cached Q5 failure")
            original(source, target)
        monkeypatch.setattr(disk, "replace", fail_q5)
        failed = await call(c, third)
        assert failed["error"]["code"] == "E-16" and not c.store.artifacts[third.session]
        assert not c.store.calls[third.session][-1].executed
        assert not list((c.store.directory(third) / "artifacts").iterdir())
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_cache_staging_cleanup_failure_is_e16_without_handles(gateway_case, monkeypatch):
    c = gateway_case
    synthetic_checkpoint(c)
    a, b = await create(c, 0), await create(c, 1)
    await c.bridge.start()
    try:
        await call(c, a)
        original = c.executor.cache.cleanup
        def failure(path):
            if path.name.startswith("_cache-"):
                raise OSError("synthetic cache materialization cleanup failure")
            original(path)
        monkeypatch.setattr(c.executor.cache, "cleanup", failure)
        result = await call(c, b)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert not c.store.artifacts[b.session]
        assert not (c.store.directory(b) / "artifacts/c-0000").exists()
        assert c.store.calls[b.session][-1].status == "FAILED"
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_rollback_disk_failure_cannot_recover_as_success(gateway_case, monkeypatch):
    from ddagent.gateway.sessions import SessionStore

    c = gateway_case
    synthetic_checkpoint(c)
    state = await create(c, 0)
    await c.bridge.start()
    try:
        with monkeypatch.context() as patch:
            def failure(*args):
                raise OSError("synthetic storage failure during publish and rollback")
            patch.setattr(c.executor.cache, "publish", failure)
            patch.setattr(disk, "truncate_jsonl", failure)
            result = await call(c, state)
        assert result["status"] == "failed" and result["error"]["code"] == "E-16"
        assert state.state == "infra_aborted" and not c.store.artifacts[state.session]
        fresh = SessionStore(c.config, c.paths)
        fresh.load()
        assert not fresh.artifacts[state.session]
        assert [r.status for r in fresh.calls[state.session]] == ["FAILED"]
        assert fresh.calls[state.session][0].observation["status"] == "failed"
        assert fresh.get(state.session).state == "infra_aborted"
        assert not (fresh.directory(state) / "output_pending.json").exists()
        assert (fresh.directory(state) / "_output_recovery/c-0000.json").exists()
    finally:
        await c.bridge.stop()


@pytest.mark.anyio
async def test_persistent_rollback_failures_recover_preserving_prior_success(gateway_case, monkeypatch):
    from ddagent.gateway import executor as module
    from ddagent.gateway.sessions import SessionStore

    c = gateway_case
    synthetic_checkpoint(c)
    state = await create(c, 0)
    await c.bridge.start()
    try:
        # Prior valid SAR call, then optical call with independent cache key.
        post = next(r for r in c.store.inputs[state.session] if r.role == "post_image")
        post.declared.modality = "sar"
        prior = await c.executor.handle_call("seg_building_damage_opt_sar", {"session": state.session, **SEG})
        assert prior["status"] == "ok"
        post.declared.modality = "optical"
        stable = c.store.artifacts[state.session]["@s0.mask_path"]
        before = Path(stable.path).read_bytes()
        publish, write, persist = c.executor.cache.publish, disk.write_json, c.store.persist
        unavailable = False
        def fail(*args):
            raise OSError("synthetic persistent rollback disk failure")
        def publish_then_fail(*args):
            nonlocal unavailable
            publish(*args)
            unavailable = True
            fail()
        def conditional_write(*args):
            if unavailable:
                fail()
            return write(*args)
        def conditional_persist(*args):
            if unavailable:
                fail()
            return persist(*args)
        with monkeypatch.context() as patch:
            patch.setattr(c.executor.cache, "publish", publish_then_fail)
            patch.setattr(c.executor.cache, "remove", fail)
            patch.setattr(disk, "truncate_jsonl", fail)
            patch.setattr(disk, "write_json", conditional_write)
            patch.setattr(c.store, "persist", conditional_persist)
            patch.setattr(module, "discard_outputs", fail)
            result = await call(c, state)
        assert result["error"]["code"] == "E-16" and state.state == "infra_aborted"
        directory = c.store.directory(state)
        assert (directory / "output_pending.json").exists()
        journal = json.loads((directory / "output_pending.json").read_text())
        key = journal["cache_key"]
        assert (c.paths.cache_root / key).is_dir() and key in c.executor.cache.uncommitted
        with pytest.raises(ValueError, match="not committed"):
            c.executor.cache.materialize(key, {}, directory, "c-0009")
        fresh = SessionStore(c.config, c.paths)
        fresh.load()
        assert list(fresh.artifacts[state.session]) == [stable.handle]
        assert Path(stable.path).read_bytes() == before
        assert [row.status for row in fresh.calls[state.session]] == ["SUCCEEDED", "FAILED"]
        assert fresh.get(state.session).state == "infra_aborted"
        assert not (c.paths.cache_root / key).exists()
        assert not (directory / "artifacts/c-0001").exists()
        assert (directory / "_output_recovery/c-0001.json").exists()
        assert not (directory / "output_pending.json").exists()
        SessionStore(c.config, c.paths).load()  # Recovery is repeatable after completion.
    finally:
        await c.bridge.stop()
