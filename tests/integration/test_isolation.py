"""Interleaved real HTTP sessions, atomic disconnect and cache-only concurrency."""

import copy
import json
from pathlib import Path
from urllib.parse import urlsplit

import anyio
import pytest

from ddagent.gateway.idempotency import idempotency_key
from ddagent.hashing import canonical_json, sha256_file_uncached
from ddagent.ids import session_dir_id

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}
pytestmark = pytest.mark.anyio


def ledger(c, token):
    directory = c.scopes[token]
    result = json.loads((directory / "ledger.json").read_text(encoding="utf-8"))
    assert result == json.loads((directory / "artifacts.json").read_text(encoding="utf-8"))
    calls = c.calls(token)
    by_id = {row["call_id"]: row for row in calls}
    for artifact in result:
        path = Path(artifact["path"])
        assert path.is_relative_to(directory / "artifacts")
        assert path.parent.name == artifact["call_id"] and path.is_file()
        assert sha256_file_uncached(path) == artifact["sha256"]
        source = by_id[artifact["call_id"]]
        assert source["status"] == "SUCCEEDED" and artifact["handle"] in source["outputs"]
        scope = source["scope"]
        assert artifact["key"] == f"{scope['run_id']}/{scope['task_id']}/{scope['attempt_id']}/{artifact['handle']}"
    assert not (directory / "output_pending.json").exists()
    assert not list((directory / "artifacts").glob("_cache-*"))
    return result


@pytest.mark.parametrize("gateway_process", [{"isolation_server": True}], indirect=True)
@pytest.mark.parametrize("other_task", [0, 1], ids=["same-task", "different-task"])
async def test_twenty_interleaved_calls_are_scoped(isolation_client, other_task):
    c = isolation_client
    tokens = [await c.create("interleave-left"), await c.create("interleave-right", task=other_task)]
    vectors = {}
    for token in tokens:
        seg = await c.call(token, "seg_building_damage", **SEG)
        vector = await c.call(token, "ras_vectorize", mask_path=seg["result"]["mask_path"],
                              classes=[3], pixel_size_m=.3)
        assert vector["status"] == "ok"
        vectors[token] = vector["result"]["vector_path"]
    observations = {token: [] for token in tokens}

    async def buffer(token, distance):
        obs = await c.call(token, "vec_buffer", vector_path=vectors[token], meter=distance)
        assert obs["status"] == "ok", obs
        observations[token].append(obs)
    for index in range(20):
        async with anyio.create_task_group() as group:
            for token in tokens:
                group.start_soon(buffer, token, index + 1)
    all_paths = []
    for token in tokens:
        records, artifacts = c.calls(token), ledger(c, token)
        assert len(records) == 22 and len(artifacts) == 22
        assert [r["step_idx"] for r in records] == list(range(22))
        assert all(r["scope"]["session"] == token and r["executed"] and r["status"] == "SUCCEEDED" for r in records)
        assert [o["result"]["buffer_path"] for o in observations[token]] == [f"@s{i}.buffer_path" for i in range(2, 22)]
        for row in records:
            assert str(c.scopes[tokens[1 - tokens.index(token)]]) not in canonical_json(row)
            if row["outputs"]:
                raw_path = row["raw_output"][row["outputs"][0].split(".")[1]]
                expected = session_dir_id(row["scope"]["run_id"], row["scope"]["task_id"], "a1")
                assert Path(raw_path).parent.name == expected
                assert not Path(raw_path).exists()  # moved before success was returned
        all_paths.append({a["path"] for a in artifacts})
        state = (await c.admin.get(f"/admin/sessions/{token}")).json()
        assert state["state"] == "open" and state["next_step"] == 22
    assert all_paths[0].isdisjoint(all_paths[1])
    accepted = [json.loads(row) for row in (c.gateway.root / "accepted.jsonl").read_text().splitlines()]
    assert len(accepted) == 44 and len({r["session_dir_id"] for r in accepted}) == 2


@pytest.mark.parametrize("gateway_process", [{"isolation_server": True}], indirect=True)
async def test_a2_rejects_a1_old_mask_and_unregistered_handle(isolation_client):
    c = isolation_client
    first = await c.create("stale-attempt")
    failed = await c.call(first, "seg_building_damage", **SEG)
    assert failed["error"]["code"] == "E-06" and failed["status"] == "failed"
    old = Path(c.calls(first)[0]["raw_output"]["mask_path"])
    assert old.exists()
    before = old.read_bytes(), old.stat().st_mtime_ns
    closed = await c.admin.post(f"/admin/sessions/{first}/close", json={"reason": "infra_aborted"})
    assert closed.status_code == 200 and closed.json()["state"] == "infra_aborted"
    second = await c.create("stale-attempt")
    assert c.scopes[second].name == "a2"
    rejected = await c.call(second, "seg_building_damage", **SEG)
    assert rejected["status"] == "failed" and rejected["error"]["code"] == "E-16"
    assert c.calls(second)[0]["raw_output"]["mask_path"] == str(old)
    assert c.calls(second)[0]["outputs"] == []
    missing = await c.call(second, "ras_area", mask_path="@s0.mask_path", pixel_size_m=.3, classes=[3])
    assert missing["error"]["code"] == "E-05" and not c.calls(second)[1]["executed"]
    assert (await c.call(second, "ledger_list_artifacts"))["result"]["artifacts"] == []
    assert (old.read_bytes(), old.stat().st_mtime_ns) == before
    assert (await c.call(second, "calc_div", a=2, b=1))["result"]["ratio"] == 2
    assert not list((c.scopes[second] / "artifacts").rglob("*.*"))


@pytest.mark.parametrize("gateway_process", [{"isolation_server": True}], indirect=True)
async def test_actual_http_disconnect_finishes_atomic_call_and_releases_locks(isolation_client):
    c = isolation_client
    token = await c.create("disconnect-atomic")
    url = urlsplit(c.gateway.url)
    body = canonical_json({"jsonrpc": "2.0", "id": 987654, "method": "tools/call", "params": {
        "name": "seg_building_damage", "arguments": {"session": token, **SEG}}}).encode()
    headers = (f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{url.port}\r\n"
        f"Authorization: {c.gateway.agent['Authorization']}\r\n"
        f"Mcp-Session-Id: {c.transport_id()}\r\nMCP-Protocol-Version: 2025-11-25\r\n"
        f"Accept: application/json, text/event-stream\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()
    connection = await anyio.connect_tcp("127.0.0.1", url.port)
    try:
        await connection.send(headers + body)
        with anyio.fail_after(10):
            marker = c.gateway.root / "accepted.jsonl"
            while not marker.exists():
                await anyio.sleep(.01)
        # The bridge acknowledged admission and is still sleeping: close a real
        # socket now, without sending an MCP cancellation request.
        assert c.calls(token) == []
    finally:
        await connection.aclose()
    with anyio.fail_after(10):
        while not c.calls(token):
            await anyio.sleep(.02)
    first = c.calls(token)[0]
    assert first["status"] == "SUCCEEDED" and first["outputs"] == ["@s0.mask_path"]
    assert len(ledger(c, token)) == 1 and not (c.scopes[token] / "output_pending.json").exists()
    with anyio.fail_after(10):
        assert (await c.call(token, "seg_building_damage", **SEG)) == first["observation"]
        assert (await c.call(token, "calc_div", a=3, b=2))["result"]["ratio"] == 1.5
        other = await c.create("after-disconnect")
        assert (await c.call(other, "seg_building_damage", **SEG))["status"] == "ok"
    assert len(ledger(c, token)) == len(ledger(c, other)) == 1


def scoped_record(record, token, directory):
    """Strip only proven scope identity and the three wall-time measurements."""
    result = copy.deepcopy(record)
    assert result["idempotency_key"] == idempotency_key(token, "seg.building_damage", {
        name: str(directory.parents[3] / "public/images" / filename) for name, filename in
        (("pre_image_path", "pre_opt.tif"), ("post_image_path", "post_opt.tif"))})
    result["idempotency_key"] = "<session-derived-key>"
    result["scope"]["run_id"], result["scope"]["session"] = "<run>", "<session>"
    raw = result["raw_output"]
    raw["mask_path"] = str(Path(raw["mask_path"]).relative_to(directory))
    for key in ("started_at", "ended_at", "runtime_s"):
        result["metrics"].pop(key)
    return result


@pytest.mark.parametrize("gateway_process", [{"isolation_server": True, "checkpoint": True}], indirect=True)
async def test_four_cache_hits_match_serial_observation_bytes_and_records(isolation_client):
    c = isolation_client
    warm = await c.create("cache-warm")
    assert (await c.call(warm, "seg_building_damage", **SEG))["status"] == "ok"
    assert c.calls(warm)[0]["executed"]
    serial = [await c.create(f"cache-serial-{i}") for i in range(4)]
    parallel = [await c.create(f"cache-parallel-{i}") for i in range(4)]
    serial_obs = [await c.call(token, "seg_building_damage", **SEG) for token in serial]
    parallel_obs = {}
    ready = anyio.Event()
    async def run(token):
        await ready.wait()
        parallel_obs[token] = await c.call(token, "seg_building_damage", **SEG)
    async with anyio.create_task_group() as group:
        for token in parallel:
            group.start_soon(run, token)
        ready.set()
    for i, (left, right) in enumerate(zip(serial, parallel, strict=True)):
        assert c.texts[left][0].encode("utf-8") == c.texts[right][0].encode("utf-8")
        assert canonical_json(serial_obs[i]) == canonical_json(parallel_obs[right])
        a, b = c.calls(left)[0], c.calls(right)[0]
        assert a["metrics"]["cache_hit"] and b["metrics"]["cache_hit"]
        assert not a["executed"] and not b["executed"]
        assert a["resolved_args"] is b["resolved_args"] is None
        assert scoped_record(a, left, c.scopes[left]) == scoped_record(b, right, c.scopes[right])
        la, lb = ledger(c, left)[0], ledger(c, right)[0]
        for artifact, token in ((la, left), (lb, right)):
            assert artifact["cache"]["hit"] and artifact["cache"]["cache_key"] == a["cache_key"]
            artifact["path"] = str(Path(artifact["path"]).relative_to(c.scopes[token]))
            artifact["key"] = artifact["key"].split("/", 1)[1]  # only run_id differs
            artifact.pop("created_at")
        assert la == lb
    assert len((c.gateway.root / "accepted.jsonl").read_text().splitlines()) == 1
