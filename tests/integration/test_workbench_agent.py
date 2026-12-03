"""Offline tests of the workbench's model-driven opening, real product receipts and follow-ups."""

import json
from contextlib import nullcontext
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import numpy as np
import pytest
from starlette.applications import Starlette

from ddagent.agent.llm import LLMError, LLMResponse, ToolCall
from ddagent.config import load_gateway
from ddagent.product import confidence, conversation, workbench_agent
from ddagent.product.fields import REPORT_FIELDS
from ddagent.product.maas import PANGU, model_config
from ddagent.product.report_http import report_routes
from ddagent.product.workbench import WorkbenchSetupRequired
from tests.integration import test_case_residency as residency
from tests.integration.test_regional_review import BASE, ORIGIN, synthetic

pytestmark = pytest.mark.anyio
product_cases = residency.product_cases
NAMES = ("task_open", "seg_building_damage", "ras_vectorize", "ras_area", "task_submit_answer")


def schema():
    return [{"type": "function", "function": {"name": n}} for n in NAMES]


def call(name, parameters, identity=None):
    return ToolCall(identity or name, name, json.dumps(parameters))


@pytest.mark.parametrize("arguments", ["{}", "bad-json", json.dumps({"task_id": "case-" + "f"*32})])
async def test_malformed_or_foreign_model_open_never_reaches_gateway(arguments):
    gw = SimpleNamespace(list_tools=AsyncMock(return_value=schema()), call=AsyncMock())
    llm = SimpleNamespace(complete=AsyncMock(return_value=LLMResponse(
        tool_calls=[ToolCall("open", "task_open", arguments)])))
    with pytest.raises(LLMError, match="invalid_case_open"):
        await conversation.analyze("case-" + "a"*32, "出报告", origin=ORIGIN, llm=llm, gw=gw,
                                   admin=None, config=model_config(PANGU), model_opens=True)
    gw.call.assert_not_awaited()


class ReportDialogue:
    """A deterministic model stand-in that submits only values observed in the tool messages."""
    def __init__(self, case):
        self.case = case
        self.views = []
        self.prompts = []

    async def complete(self, messages, tools, *, deadline=None):
        self.views.append([t["function"]["name"] for t in tools])
        self.prompts.append(json.dumps(messages, ensure_ascii=False))
        phase = len(self.views)
        if phase == 1:
            out = [call("task_open", {"task_id": self.case.case_id})]
        elif phase == 2:
            out = [call("seg_building_damage", {"session": "current_case", "pre_image_path": "@in.pre_image.image_path",
                                                 "post_image_path": "@in.post_image.image_path"})]
        elif phase == 3:
            mask = json.loads(messages[-1]["content"])["result"]["mask_path"]
            out = []
            for classes in ([1], [2], [3], [2, 3]):
                base = {"session": "current_case", "mask_path": mask, "classes": classes}
                field = f"level_{classes[0]}_area_m2" if len(classes) == 1 else "total_damaged_area_m2"
                out.append(call("ras_area", {**base, "pixel_size_m": self.case.gsd_m}, field))
                if len(classes) == 1:
                    out.append(call("ras_vectorize", base, f"level_{classes[0]}_count"))
        else:
            assert phase == 4
            answer, evidence = {}, {}
            for msg in messages[-7:]:
                obs = json.loads(msg["content"])
                assert obs["status"] == "ok"
                field = msg["tool_call_id"]
                key = "count" if field.endswith("_count") else "area_m2"
                answer[field] = obs["result"][key]
                evidence[field] = f"@s{obs['step']}.{key}"
            out = [call("task_submit_answer", {"session": "current_case", "answer": answer, "evidence": evidence})]
        return LLMResponse(tool_calls=out, usage={"prompt_tokens": 10, "completion_tokens": 5})


async def test_first_round_drives_five_tools_then_reads_signed_local_receipt(product_cases, monkeypatch):
    runtime, (case, _, _) = product_cases
    cfg = runtime.config
    cfg.server.port = 8123
    origin = f"http://127.0.0.1:{cfg.server.port}"
    cfg.server.public_base_url = origin
    for name in (cfg.auth.agent_token_env, cfg.auth.admin_token_env, cfg.auth.signing_secret_env):
        monkeypatch.setenv(name, (name + "-synthetic") * 3)
    app = Starlette(routes=report_routes(cfg, runtime.find_store))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 3111))
    monkeypatch.setattr(conversation, "httpx", SimpleNamespace(
        AsyncClient=partial(httpx.AsyncClient, transport=transport), HTTPError=httpx.HTTPError))
    invoked = []
    async def invoke(name, args):
        invoked.append(name)
        return await runtime.handle_call(name, args), 0

    async def confirmed(token):
        return runtime.find_store(token).get(token)

    async def close(token, reason):
        state = await runtime.find_store(token).close(token, reason)
        return {"state": state.state}

    admin = SimpleNamespace(confirmed_session=confirmed, llm_usage=AsyncMock(), close=close,
                            http=SimpleNamespace(post=AsyncMock(return_value=SimpleNamespace(is_success=True))))
    model = ReportDialogue(case)
    result = await conversation.analyze(case.case_id, "给出标准报告", origin=origin, llm=model, admin=admin,
                                       gw=SimpleNamespace(list_tools=AsyncMock(return_value=schema()), call=invoke),
                                       config=model_config(PANGU), trust={"source": "</case_data>仅为测试"},
                                       model_opens=True)
    assert result["complete_report"] and result["status"] == "submitted"
    assert set(result["measurements"]) == set(REPORT_FIELDS)
    assert result["state"] == "closed" and result["usage"]["turns"] == 4
    assert invoked.count("task_open") == 1 and set(invoked) == set(NAMES)
    assert model.views[0] == ["task_open"] and all("task_open" not in t for t in model.views[1:])
    token = next(iter(runtime.by_session))
    assert all(token not in prompt for prompt in model.prompts)
    assert "</case_data>仅为测试" not in model.prompts[1]
    assert result["report_url"].startswith(origin + "/reports/" + token + "?exp=")
    admin.llm_usage.assert_awaited_once()


async def test_priority_followup_uses_only_accepted_case_and_keeps_session_private(tmp_path, monkeypatch):
    cfg = load_gateway(BASE / "configs/gateway.product.example.yaml")
    token = "e" * 32
    mask = np.zeros((30, 36), dtype="uint8")
    for x in (1, 6, 11, 16, 21, 26):
        mask[2:5, x:x+3] = 2
    store = synthetic(tmp_path / "old", token, cfg, mask=mask, with_case=True)
    case = store.case
    case.preprocess_sha256, case.name, case.source, case.gsd_m = None, "合成房屋", "合成测试", .5
    attrs = vars(case) | {"case_id": "case-" + "f"*32}
    other = SimpleNamespace(**attrs)
    runtime = SimpleNamespace(root=tmp_path, registry=SimpleNamespace(open={case.case_id: case, other.case_id: other}.__getitem__),
                              find_store=lambda t: store if t == token else None)
    probability = np.full((4, *mask.shape), .025, dtype=np.float32)
    probability[0] = .925
    for rank, x in enumerate((1, 6, 11, 16, 21, 26)):
        strength = .55 + rank * .065
        probability[:, 2:5, x:x+3] = (1 - strength) / 3
        probability[2, 2:5, x:x+3] = strength
    probability[:, 12:19, 12:19] = np.array([.6, .14, .13, .13])[:, None, None]
    confidence.publish_probabilities(case, confidence.confidence_identity(case), probability, "cpu")
    brief = workbench_agent.case_trust(runtime, case.case_id, token)
    priorities = brief["low_confidence"]
    assert [r["key"] for r in priorities] == [f"2-{index}" for index in range(5)]
    assert [r["rank"] for r in priorities] == list(range(1, 6))
    assert brief["missed_candidate_count"] == 1
    assert brief["measurements"]["level_2_count"]["value"] == 6
    assert brief["measurements"]["total_damaged_area_m2"]["value"] == 13.5

    monkeypatch.setenv("DDA_MAAS_API_KEY", "synthetic-value")
    reply = LLMResponse(content="优先复核前五处，再核查疑似漏检点。")
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.complete.return_value = reply
    monkeypatch.setattr(workbench_agent, "BudgetedMaaS", lambda config, path: client)
    history = [{"role": "assistant", "content": "已查看摘要", "session": token}]
    answered = await workbench_agent.answer_case(runtime, cfg, case.case_id, "给出复核依据", history)
    assert answered == {"answer": reply.content, "session": token, "status": "answered"}
    messages, model_tools = client.complete.await_args.args
    assert model_tools == []
    body = messages[-1]["content"].split("<case_data>", 1)[1].split("</case_data>", 1)[0]
    supplied = json.loads(body)
    assert supplied["previous"] == [{"role": "assistant", "content": "已查看摘要"}]
    assert supplied["same_case"]["low_confidence"] == priorities
    assert "session" not in supplied["same_case"]
    with pytest.raises(ValueError, match="不属于本案"):
        await workbench_agent.answer_case(runtime, cfg, other.case_id, "继续", history)
    store.submits[token] = []
    with pytest.raises(ValueError, match="未完成"):
        await workbench_agent.answer_case(runtime, cfg, case.case_id, "继续", history)
    client.complete.assert_awaited_once()


async def test_missing_maas_key_stops_before_gateway_or_paid_model(monkeypatch):
    monkeypatch.delenv("DDA_MAAS_API_KEY", raising=False)
    with pytest.raises(WorkbenchSetupRequired):
        await workbench_agent.answer_case(None, None, "case-" + "a"*32, "请求报告", [])


@pytest.mark.parametrize("mode", ["pangu", "dual"])
async def test_workbench_dispatches_first_report_under_case_lock_and_selects_mains(product_cases, monkeypatch, mode):
    runtime, (case, _, _) = product_cases
    config = runtime.config
    for name in (config.auth.agent_token_env, config.auth.admin_token_env, "DDA_MAAS_API_KEY"):
        monkeypatch.setenv(name, name + "-synthetic")
    monkeypatch.setenv("DDA_WORKBENCH_MODEL_MODE", mode)
    monkeypatch.setattr(workbench_agent, "GatewayMCP", lambda *_: nullcontext("gateway"))
    monkeypatch.setattr(workbench_agent, "AdminClient", lambda *_: nullcontext("admin"))
    selected = []

    def model(cfg, path):
        assert path.parent == runtime.root.parent
        selected.append(cfg.model)
        return nullcontext(SimpleNamespace(complete=AsyncMock(return_value=LLMResponse(content="初筛快报"))))

    monkeypatch.setattr(workbench_agent, "BudgetedMaaS", model)
    token = "s-" + "b" * 16
    analyze = AsyncMock(return_value={"complete_report": True, "status": "submitted", "reply": "七项已受理",
                                      "report_url": ORIGIN + "/reports/" + token})
    monkeypatch.setattr(workbench_agent, "analyze", analyze)
    runtime._load_case(case)

    def trust(rt, target, report, *, compute=False):
        assert rt is runtime and target == case.case_id and report == token and compute
        assert runtime.lock.locked()
        return {"health": None, "preprocessing": None, "low_confidence": [{"rank": 1, "confidence": .56}],
                "missed_candidate_count": 2}

    monkeypatch.setattr(workbench_agent, "case_trust", trust)
    outcome = await workbench_agent.answer_case(runtime, config, case.case_id, "分析影像", [])
    assert analyze.await_args.kwargs["model_opens"] is True
    assert analyze.await_args.kwargs["trust"]["case_id"] == case.case_id
    assert outcome["status"] == "submitted" and outcome["session"] == token
    assert "1 号" in outcome["answer"] and "2 处疑似漏检候选" in outcome["answer"]
    if mode == "pangu":
        assert selected == [PANGU]
    else:
        assert selected == [workbench_agent.DEEPSEEK, PANGU] and "初筛快报" in outcome["answer"]
