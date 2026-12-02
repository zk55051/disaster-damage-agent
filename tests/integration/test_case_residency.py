"""Synthetic case residency through the same product runtime used by MCP."""
import asyncio
from pathlib import Path

import pytest

from ddagent.config import ProductConfig, load_gateway, load_paths
from ddagent.contracts.loader import load_contracts
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.product.runtime import CaseRuntime
from tests.helpers.gateway_synthetic import setup


@pytest.fixture
async def product_cases(tmp_path):
    config = load_gateway(setup(tmp_path / "seed", 0, checkpoint=True))
    config.product = ProductConfig(registry_root=tmp_path / "cases", runtime_root=tmp_path / "runtime")
    config.demo.enabled, config.demo.task_ids = True, []
    config.group_profiles.DEMO = "base"
    config.cache.enabled = False
    paths = load_paths(config.paths_config)
    runtime = CaseRuntime(config, paths, load_contracts(config.contracts), FakeBridge(paths.bridge_tmp))
    runtime.load()
    image = Path(__file__).resolve().parents[1] / "fixtures/rasters/post_opt.png"
    cases = [runtime.registry.create(image, image, name=name, gsd=.3) for name in ("first", "second", "third")]
    try:
        yield runtime, cases
    finally:
        await runtime.stop()


async def open_case(runtime, case):
    opened = await runtime.handle_call("task_open", {"task_id": case.case_id})
    assert opened["status"] == "ok", opened
    return opened["result"]["session"]


async def segment(runtime, token):
    return await runtime.handle_call("seg_building_damage", {"session": token,
        "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})


@pytest.mark.anyio
@pytest.mark.parametrize(("capacity", "cold"), [(1, [True] * 5), (2, [True, True, False, True, True])])
async def test_case_residency_reuses_only_recent_native_groups(product_cases, capacity, cold):
    runtime, (first, second, third) = product_cases
    runtime.config.product.max_resident_cases = capacity
    sessions = []
    for case, expected_cold in zip((first, second, first, third, second), cold, strict=True):
        token = await open_case(runtime, case)
        sessions.append(token)
        if len(sessions) == 2:
            # Identical handle spelling in a new case cannot name the previous case's mask.
            missing = await runtime.handle_call("ras_area", {"session": token, "mask_path": "@s1.mask_path",
                                                             "pixel_size_m": .3, "classes": [1]})
            assert missing["error"]["code"] == "E-05"
        assert (await segment(runtime, token))["status"] == "ok"
        store = runtime.find_store(token)
        record = store.calls[token][-1]
        assert store.case == case and record.scope.session == token
        assert record.executed and not record.metrics.cache_hit and record.metrics.cold_start is expected_cold
        assert Path(store.artifacts[token][record.outputs[0]].path).is_relative_to(store.paths.runs_root)
        assert store.paths.runs_root.parent.name == store.paths.bridge_tmp.parent.name == case.case_id
        assert runtime.bridge_health()["resident_cases"] <= capacity
    assert len(set(sessions)) == 5
    assert runtime.bridge_health()["resident_cases"] == capacity
    assert not any(runtime.executors[first.case_id].bridge.alive().values())
    await runtime.stop()
    assert all(not any(runner.bridge.alive().values()) for runner in runtime.executors.values())
    assert not runtime.bridge_health()["started"]
    assert (await segment(runtime, sessions[-1]))["error"]["code"] == "E-10"


@pytest.mark.anyio
async def test_partial_start_and_shutdown_errors_preserve_other_case_ownership(product_cases, monkeypatch):
    runtime, (first, second, _) = product_cases
    first_token = await open_case(runtime, first)
    second_token = await open_case(runtime, second)
    assert (await segment(runtime, first_token))["status"] == "ok"
    first_bridge = runtime.executors[first.case_id].bridge
    second_bridge = runtime.executors[second.case_id].bridge
    start = second_bridge.start

    async def fail_after_start():
        await start()
        raise ConnectionError("synthetic partial startup")

    with monkeypatch.context() as patch:
        patch.setattr(second_bridge, "start", fail_after_start)
        assert (await segment(runtime, second_token))["error"]["code"] == "E-10"
    assert all(first_bridge.alive().values()) and not any(second_bridge.alive().values())
    assert runtime.bridge_health()["resident_cases"] == 1
    assert (await segment(runtime, second_token))["status"] == "ok"

    async def fail_stop():
        raise ConnectionError("synthetic shutdown failure")

    with monkeypatch.context() as patch:
        patch.setattr(first_bridge, "stop", fail_stop)
        with pytest.raises(ExceptionGroup, match="shutdown failed"):
            await runtime.stop()
    assert not any(second_bridge.alive().values())
    await runtime.stop()
    assert not any(first_bridge.alive().values())


@pytest.mark.anyio
async def test_shutdown_waits_for_active_case_and_refuses_queued_calls(product_cases, monkeypatch):
    runtime, (first, second, _) = product_cases
    first_token = await open_case(runtime, first)
    second_token = await open_case(runtime, second)
    entered, release = asyncio.Event(), asyncio.Event()
    first_bridge = runtime.executors[first.case_id].bridge
    original = first_bridge.call

    async def hold(*args):
        entered.set()
        await release.wait()
        return await original(*args)

    monkeypatch.setattr(first_bridge, "call", hold)
    async with asyncio.timeout(10):
        running = asyncio.create_task(segment(runtime, first_token))
        await entered.wait()
        closing = asyncio.create_task(runtime.stop())
        queued = asyncio.create_task(segment(runtime, second_token))
        await asyncio.sleep(0)
        assert not closing.done() and not queued.done()
        release.set()
        assert (await running)["status"] == "ok"
        await closing
        assert (await queued)["error"]["code"] == "E-10"
    assert not runtime.bridge_health()["started"]
