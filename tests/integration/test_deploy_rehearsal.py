"""T18 W rehearsal: two synthetic dev tasks, G0-G3 once, real audit/evaluation.

Run alone with --basetemp under a retained prep directory for reviewable
evidence. This is not the L/GPU/LLM/AgentArts demonstration in T18 item 7.
"""

import copy
import json
from pathlib import Path

import pytest
import yaml

from ddagent.agent.loop import RunnerConfig, run_one
from ddagent.agent.mcp_client import AdminClient, GatewayMCP
from ddagent.agent.scripted import ScriptedLLM
from ddagent.config import load_llm
from ddagent.data.io import read_json
from ddagent.eval.official import official_run
from ddagent.eval.report import generate_report
from ddagent.eval.strict import strict_run
from ddagent.eval.to_dora import convert_run
from ddagent.experiments.orchestrator import orchestrate
from ddagent.hashing import sha256_file_uncached
from ddagent.pipelines.g0_fixed import run_g0_one
from tests.integration.test_orchestrator import setup_plan

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


async def test_two_dev_tasks_each_group_once(gateway_process):
    g = gateway_process
    plan = setup_plan(g, groups=["G0", "G1", "G2", "G3"], reps=1, exp="T18synthetic")
    plan_data = yaml.safe_load(plan.read_text(encoding="utf-8"))
    plan_data["task_list"] = str(g.root / "event_split") + "#dev_task_ids"
    plan.write_text(yaml.safe_dump(plan_data), encoding="utf-8")
    # Fabricated scoring data derives only from the committed synthetic replay
    # fixture. No protected real task/gold paths or historical runs are opened.
    wrapped = read_json(ROOT / "tests/fixtures/rgold_cases.json")["wrapped"]
    task = {"question": "Estimate synthetic destroyed area.", "tools": ["seg.building_damage", "ras.area"],
            "trajectory": [copy.deepcopy(wrapped["trajectory"][0]),
                           copy.deepcopy(wrapped["trajectory"][1]["args"]["calls"][0])],
            "final_answer": {"area": 100.}, "eval_spec": {"area": "scalar_continuous"},
            "answer_format": {}, "task_category_code": "T1"}
    task_dir = g.root / "data_full/tasks"
    task_dir.mkdir(parents=True)
    (task_dir / "t1_perception_and_assessment.json").write_text(json.dumps([
        {"sample_id": f"synthetic_{index}", "tasks": [copy.deepcopy(task)]} for index in range(2)]), encoding="utf-8")
    cfg = RunnerConfig(load_llm(ROOT / "configs/llm.example.yaml"), g.root / "runs_root",
                       template_dir=ROOT / "prompts/runtime")
    common = dict(paths_config=g.root / "paths.yaml", gateway_config=g.config)
    async with AdminClient(g.url, g.env["DDA_ADMIN_TOKEN"]) as admin:
        async with GatewayMCP(g.url + "/mcp", g.env["DDA_AGENT_TOKEN"]) as gw:
            async def execute(unit, binding):
                if unit.group == "G0":
                    llm = ScriptedLLM([json.dumps({"fields": {"area": {"template": "area", "classes": [3]}}, "unsupported": []})])
                    return await run_g0_one(unit.task_id, unit.run_id, "dev", llm, gw, admin, cfg)
                def start(_, messages):
                    user = next(m["content"] for m in messages if m["role"] == "user")
                    # Session comes from the rendered user context, exactly as
                    # a model sees it; no scoring data is passed to the runner.
                    import re
                    session = re.search(r"s-[0-9a-f]{16}", user)[0]
                    return ScriptedLLM.tool("seg_building_damage", {"session": session,
                        "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
                def area(previous, messages):
                    session = json.loads(next(m["tool_calls"][0]["function"]["arguments"]
                        for m in reversed(messages) if m.get("tool_calls")))["session"]
                    return ScriptedLLM.tool("ras_area", {"session": session,
                        "mask_path": previous["result"]["mask_path"], "pixel_size_m": .3, "classes": [3]})
                def submit(previous, messages):
                    session = json.loads(next(m["tool_calls"][0]["function"]["arguments"]
                        for m in reversed(messages) if m.get("tool_calls")))["session"]
                    return ScriptedLLM.tool("task_submit_answer", {"session": session,
                        "answer": {"area": previous["result"]["area_m2"]},
                        "evidence": {"area": f"@s{previous['step']}.area_m2"}})
                return await run_one(unit.task_id, unit.group, unit.run_id, "dev",
                                     ScriptedLLM([start, area, submit]), gw, admin, cfg)
            dry = await orchestrate(ROOT, plan, dry_run=True, execute_unit=execute, admin=admin, **common)
            assert len(dry["units"]) == 8
            result = await orchestrate(ROOT, plan, execute_unit=execute, admin=admin, **common)
            assert len(result["outcomes"]) == 8 and all(r["state"] == "closed" for r in result["outcomes"])
            resumed = await orchestrate(ROOT, plan, resume=True, execute_unit=execute, admin=admin, **common)
            assert all(r["action"] == "skip_closed" for r in resumed["outcomes"])
    evaluated = []
    for group in ("G0", "G1", "G2", "G3"):
        run_id = f"T18synthetic-{group}-rep1"
        convert_run(ROOT, run_id, "dev", paths_config=g.root / "paths.yaml")
        for variant in ("raw", "resolved"):
            scores = official_run(ROOT, run_id, variant, paths_config=g.root / "paths.yaml")
            assert len(scores) == 2  # Synthetic success is not a real benchmark claim.
        strict_run(ROOT, run_id, paths_config=g.root / "paths.yaml")
        evaluated.append(run_id)
    report_json, report_md = generate_report(ROOT, "T18synthetic", paths_config=g.root / "paths.yaml")
    report = read_json(report_json)
    assert len(report["sections"]) == 12 and all(section for section in report["sections"])
    markdown = report_md.read_text(encoding="utf-8")
    assert "G0" in markdown and "G3" in markdown
    receipt = {"synthetic": True, "host": "W", "real_L_rehearsal": False, "tasks": 2, "reps": 1,
        "groups": ["G0", "G1", "G2", "G3"], "outcomes": result["outcomes"], "resume_skipped": 8,
        "evaluated": evaluated, "variants": ["raw", "resolved"], "strict": True,
        "report_json": str(report_json), "report_json_sha256": sha256_file_uncached(report_json),
        "report_markdown": str(report_md), "report_markdown_sha256": sha256_file_uncached(report_md)}
    (g.root / "artifacts/T18_rehearsal.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
