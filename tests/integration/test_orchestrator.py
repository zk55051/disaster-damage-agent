"""Actual loopback admin/MCP, ScriptedLLM, FakeBridge and public dev manifests."""

import json
import shutil
from pathlib import Path

import httpx
import pytest
import yaml

from ddagent.agent.loop import RunnerConfig, run_one
from ddagent.agent.mcp_client import AdminClient, GatewayMCP
from ddagent.agent.scripted import ScriptedLLM
from ddagent.config import load_exp_plan, load_llm
from ddagent.data.io import read_json
from ddagent.experiments.orchestrator import orchestrate
from ddagent.experiments.plan import prepare
from tests.helpers import openai_synthetic as fake_openai

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


def setup_plan(gateway, *, groups=None, reps=1, exp="fabricated"):
    plan = load_exp_plan(ROOT / "configs/exp_plan_1126.example.yaml").model_dump(mode="json")
    plan.update(exp_id=exp, split="dev", task_list="event_split#dev_task_ids", reps=reps,
                groups=groups or ["G1", "G2"], require_cache_warm=False, gateway_url=gateway.url)
    plan["references"] = {"rgold": {"enabled": False}, "rref": {"enabled": False, "reps": 1},
                          "agentarts_g3": {"enabled": False, "reps": 1}}
    ids = ["synthetic_0_task0", "synthetic_1_task0"]
    (gateway.root / "event_split").write_text(json.dumps({"dev_task_ids": ids, "test_task_ids": [],
        "dev_events": ["synthetic"], "test_events": []}), encoding="utf-8")
    file = gateway.root / "plan.yaml"
    file.write_text(yaml.safe_dump(plan), encoding="utf-8")
    return file


async def test_dryrun_zero_sessions_normal_resume_only_closed_and_infra_a2(gateway_process):
    g = gateway_process
    file = setup_plan(g)
    common = dict(paths_config=g.root / "paths.yaml", gateway_config=g.config)
    cfg = RunnerConfig(load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={
        "base_url": "http://127.0.0.1:9/v1", "model": "fabricated"}), g.root / "runs_root")
    counts = {}
    async with AdminClient(g.url, g.env["DDA_ADMIN_TOKEN"]) as admin:
        async with GatewayMCP(g.url + "/mcp", g.env["DDA_AGENT_TOKEN"]) as gw:
            async def execute(unit, binding):
                key = (unit.group, unit.task_id)
                counts[key] = counts.get(key, 0) + 1
                if unit.group == "G2" and unit.task_id == "synthetic_0_task0" and counts[key] == 1:
                    await admin.new_session(run_id=unit.run_id, task_id=unit.task_id, group=unit.group)
                    raise OSError("synthetic runner crash after create")
                return await run_one(unit.task_id, unit.group, unit.run_id, "dev",
                    ScriptedLLM(['<Answer>{"area":1}</Answer>']), gw, admin, cfg)
            dry = await orchestrate(g.root, file, dry_run=True, execute_unit=execute, admin=admin, **common)
            assert len(dry["units"]) == 4 and not list((g.root / "runs_root").glob("*/index.jsonl"))
            assert counts == {}
            result = await orchestrate(g.root, file, execute_unit=execute, admin=admin, **common)
            assert all(row["state"] == "closed" for row in result["outcomes"])
            assert counts[("G2", "synthetic_0_task0")] == 2
            previous = counts.copy()
            resumed = await orchestrate(g.root, file, resume=True, execute_unit=execute, admin=admin, **common)
            assert all(r["action"] == "skip_closed" for r in resumed["outcomes"]) and counts == previous
    directory = g.root / "runs_root/fabricated-G2-rep1/synthetic_0_task0"
    assert read_json(directory / "a1/replay_record.json")["state"] == "infra_aborted"
    assert read_json(directory / "a2/replay_record.json")["state"] == "closed"
    reruns = [json.loads(line) for line in (g.root / "artifacts/infra_reruns.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(reruns) == 1 and reruns[0]["to_attempt"] == "a2"


async def test_interrupted_open_submitted_and_failed_a2_retained(gateway_process):
    g = gateway_process
    file = setup_plan(g, groups=["G1"], exp="interrupted")
    common = dict(paths_config=g.root / "paths.yaml", gateway_config=g.config)
    calls = []
    async with AdminClient(g.url, g.env["DDA_ADMIN_TOKEN"]) as admin:
        opened = await admin.new_session(run_id="interrupted-G1-rep1", task_id="synthetic_0_task0", group="G1")
        submitted = await admin.new_session(run_id="interrupted-G1-rep1", task_id="synthetic_1_task0", group="G1")
        await admin.fallback_submit(submitted["session"], answer={"area": 1}, raw_text="fabricated")
        async def crash(unit, binding):
            calls.append(unit.task_id)
            await admin.new_session(run_id=unit.run_id, task_id=unit.task_id, group=unit.group)
            raise OSError("fabricated second failure")
        result = await orchestrate(g.root, file, resume=True, execute_unit=crash, admin=admin, **common)
        assert calls == ["synthetic_0_task0"]
        assert {r["state"] for r in result["outcomes"]} == {"closed", "infra_aborted"}
        before = calls.copy()
        await orchestrate(g.root, file, resume=True, execute_unit=crash, admin=admin, **common)
        assert calls == before
        assert (await admin.get_session(opened["session"]))["state"] == "infra_aborted"
    assert not list((g.root / "runs_root").rglob("a3"))


async def test_test_gate_health_and_concurrency_are_fail_closed(gateway_process):
    g = gateway_process
    file = setup_plan(g)
    plan = yaml.safe_load(file.read_text(encoding="utf-8"))
    plan.update(split="test", reps=3, task_list="configs/preregistration.json#test_task_ids")
    file.write_text(yaml.safe_dump(plan), encoding="utf-8")
    with pytest.raises(ValueError, match="stage 1 and stage 2"):
        prepare(g.root, file, paths_config=g.root / "paths.yaml", preregistration="configs/preregistration.json")
    file = setup_plan(g)
    for health in ({"ok": False}, {"ok": True, "bridge": {"servers_alive": {"perception": False}}}):
        transport = httpx.MockTransport(lambda request, body=health: httpx.Response(200, json=body))
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(ValueError, match="healthy"):
                await orchestrate(g.root, file, paths_config=g.root / "paths.yaml", gateway_config=g.config,
                                  dry_run=True, health_client=client)
    plan = yaml.safe_load(file.read_text(encoding="utf-8"))
    plan["concurrency"]["sessions"] = 2
    file.write_text(yaml.safe_dump(plan), encoding="utf-8")
    with pytest.raises((ValueError, OSError)):
        await orchestrate(g.root, file, paths_config=g.root / "paths.yaml", gateway_config=g.config, dry_run=True)


async def test_default_orchestrator_client_path_with_loopback_llm(gateway_process, monkeypatch):
    g = gateway_process
    file = setup_plan(g, groups=["G1"], exp="default-path")
    shutil.copytree(ROOT / "prompts/runtime", g.root / "prompts/runtime")
    for name, value in g.env.items():
        if name.startswith("DDA_"):
            monkeypatch.setenv(name, value)
    monkeypatch.setenv("FABRICATED_EXP_KEY", "fabricated-exp-key")
    with fake_openai.serve([(200, fake_openai.completion(content='<Answer>{"area":1}</Answer>'), {})] * 2) as service:
        llm = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={
            "base_url": service.url, "model": "fabricated", "api_key_env": "FABRICATED_EXP_KEY"})
        config = g.root / "llm.yaml"
        config.write_text(yaml.safe_dump(llm.model_dump(mode="json")), encoding="utf-8")
        result = await orchestrate(g.root, file, paths_config=g.root / "paths.yaml",
                                   gateway_config=g.config, llm_config=config)
        assert len(service.requests) == 2
    assert len(result["outcomes"]) == 2 and all(row["state"] == "closed" for row in result["outcomes"])
    for row in result["outcomes"]:
        replay = read_json(g.root / "runs_root" / row["run_id"] / row["task_id"] / "a1/replay_record.json")
        assert replay["final"]["submitted_by"] == "fallback" and replay["llm"]["model"] == "fabricated"
