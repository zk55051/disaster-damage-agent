"""MaaS orchestration for a registered case; resolve every reported quantity from local receipts."""

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import anyio
import numpy as np

from ddagent.agent.llm import LLMError
from ddagent.agent.mcp_client import AdminClient, GatewayMCP
from ddagent.ids import SESSION_PATTERN
from ddagent.ops.redact import redact
from ddagent.product import confidence
from ddagent.product.conversation import PRODUCT_INSTRUCTIONS, analyze, receipt_reply
from ddagent.product.health import LAMPS, backfill_health, read_health, read_preprocess
from ddagent.product.maas import DEEPSEEK, PANGU, BudgetedMaaS, model_config
from ddagent.product.metadata import case_data_block
from ddagent.product.report_http import _files, _read, report_inventory
from ddagent.product.review_confidence import load_review_confidence

REPO = Path(__file__).resolve().parents[3]
PRODUCT_PROMPT = REPO / "prompts/product/agentarts_n18_v6.txt"


def _case_brief(case, health):
    pre = read_preprocess(case)
    return {"case_id": case.case_id, "name": case.name, "source": case.source,
            "health": {k: health[k] for k in ("status", "advice", "reasons")} if health else None,
            "preprocessing": {k: pre[k] for k in ("source_gsd_m", "working_gsd_m", "gsd_source",
                                                    "resampled", "registration")} if pre else None,
            "working_gsd_m": case.gsd_m, "low_confidence": None, "missed_candidate_count": None}


def case_trust(runtime, case_id, token=None, *, compute=False):
    case = runtime.registry.open(case_id)
    brief = _case_brief(case, read_health(case))
    if not token:
        return brief
    store = runtime.find_store(token)
    if not store or store.case.case_id != case_id:
        raise ValueError("报告不属于本案")
    session = store.get(token)
    if not session or session.task_id != case_id + "_task0":
        raise ValueError("报告与本案任务不符")
    files = _files(store, session)
    report = json.loads(_read(store, session, files, "receipt.json"))
    if (report["schema"] != "case-report-v1" or report["case_id"] != case_id or not report["complete"]
            or report["weight_sha256"] != case.weight_sha256):
        raise ValueError("需已受理的同案完整报告")
    inventory = report_inventory(store, session, report, files)
    review = load_review_confidence(case, inventory)
    if review is None and compute:
        # The caller holds this runtime and native bridge's locks until publication finishes.
        import torch

        from ddagent.product.dora_compat import building_probabilities

        device = "cuda" if torch.cuda.is_available() else "cpu"
        identity = confidence.confidence_identity(case)
        model = confidence.load_fixed_model(case.public_root / "checkpoints")
        images = case.public_root / "images"
        probabilities = building_probabilities(model, images / case.pre_rel, images / case.post_rel,
                                               device, case.public_root.parent)
        levels = np.array([0, *(r["level"] for r in inventory.regions.values())], dtype=np.uint8)
        confidence.require_matching_mask(probabilities, levels[inventory.grid])
        confidence.publish_probabilities(case, identity, probabilities, device)
        del model, probabilities
        review = load_review_confidence(case, inventory)
    if review is not None:
        scores = review["scores"]
        brief["low_confidence"] = [
            {"rank": i, "key": region["key"], "level": region["level"], "confidence": scores[region["key"]],
             "centroid_px": region["centroid_px"]}
            for i, region in enumerate(inventory.ordered("damaged", scores)[:5], 1)]
        brief["missed_candidate_count"] = review["missed_candidate_count"]
    brief["measurements"] = receipt_reply(report)[1]["measurements"]
    brief["receipt_sha256"] = files["receipt.json"]["sha256"]
    return brief


def review_advice(brief):
    lines = []
    if health := brief["health"]:
        lines.append(f"体检为{LAMPS[health['status']]}。{' '.join(health['reasons'])} {health['advice']}")
    if (pre := brief["preprocessing"]) and pre["resampled"]:
        lines.append(f"原图 {pre['source_gsd_m']:.3g} 米/像元，已重采样到 {pre['working_gsd_m']:.3g} 米/像元。")
    if pre and (reg := pre["registration"])["applied"]:
        lines.append(f"双期影像已平移对齐，原始偏移 {reg['shift_px']:.1f} 像元，请优先核查重叠区边缘。")
    if brief["low_confidence"]:
        lines.append("优先复核 " + "、".join(
            f"{row['rank']} 号（模型可信度 {row['confidence']:.2f}）" for row in brief["low_confidence"]) + "。")
    if brief["missed_candidate_count"] is not None:
        lines.append(f"另有 {brief['missed_candidate_count']} 处疑似漏检候选，前五处供人工排查，未计入自动损毁总数。")
    return "\n".join(lines)


async def _explain(client, question, history, brief):
    references = []
    for name in ("损毁等级说明", "可信度体检怎么看", "人工复核怎么用", "应急统计与农房核损口径说明"):
        references.append({"document": name, "text": (REPO / "docs/kb" / (name + ".md")).read_text("utf8")[:2200]})
    supplied = {"same_case": brief, "references": references, "previous": [
        {"role": r["role"], "content": redact(r["content"])[:900]} for r in history[-6:]]}
    prompt = PRODUCT_PROMPT.read_text("utf8") + (
        "\n根据本案已验回执回答，逐项沿用测量单位与步骤引用。需要新统计或其他来源时，"
        "说明还缺什么证据。不能根据聊天历史生成新的实测值。若问政务快报，以约200字呈报。")
    result = await client.complete([{"role": "system", "content": prompt},
                                    {"role": "user", "content": case_data_block(supplied) + "\n" + question}], [])
    if not result.content:
        raise ValueError("未收到研判说明")
    return redact(result.content)


async def answer_case(runtime, config, case_id, question, history):
    from ddagent.product.workbench import WorkbenchSetupRequired, report_progress

    if not os.getenv("DDA_MAAS_API_KEY"):
        raise WorkbenchSetupRequired()
    mode = os.getenv("DDA_WORKBENCH_MODEL_MODE", "pangu")
    if mode not in {"pangu", "dual"}:
        raise ValueError("工作台模型模式无效")
    # Both configurations target the same regional endpoint and the same cumulative allowance.
    ledger = runtime.root.parent / "n18-maas-usage.sqlite3"
    previous = next((r["session"] for r in reversed(history) if r.get("session")), None)
    if previous:
        brief = await anyio.to_thread.run_sync(case_trust, runtime, case_id, previous)
        report_progress("report", "正在依据本案已受理的统计与质量记录回答追问")
        async with BudgetedMaaS(model_config(PANGU), ledger) as client:
            reply = await _explain(client, question, history, brief)
        return {"answer": reply, "session": previous, "status": "answered"}

    case = await anyio.to_thread.run_sync(runtime.registry.open, case_id)
    health = await anyio.to_thread.run_sync(backfill_health, case)
    brief = await anyio.to_thread.run_sync(_case_brief, case, health)
    if health["status"] == "red":
        return {"answer": review_advice(brief), "session": None, "status": "red"}
    report_progress("agent", "华为云 MaaS 正在调度本机五工具")
    origin = f"http://127.0.0.1:{config.server.port}"
    cfg = model_config(PANGU if mode == "pangu" else DEEPSEEK)
    async with (GatewayMCP(origin + "/mcp", os.environ[config.auth.agent_token_env]) as gw,
                AdminClient(origin, os.environ[config.auth.admin_token_env]) as admin,
                BudgetedMaaS(cfg, ledger) as client):
        # Propagate provider errors outside the MCP task group to retain their safe error code.
        failure = None
        try:
            result = await analyze(case_id, question, origin=origin, llm=client, gw=gw, admin=admin, config=cfg,
                                   model_opens=True, trust=brief,
                                   instructions=PRODUCT_INSTRUCTIONS + "\n" + PRODUCT_PROMPT.read_text("utf8"))
        except LLMError as exc:
            failure = exc
    if failure:
        raise failure
    if not result.get("complete_report"):
        return {"answer": result["reply"], "session": None, "status": result["status"]}
    token = urlsplit(result["report_url"]).path.split("/")[-1]
    if not re.fullmatch(SESSION_PATTERN, token):
        raise ValueError("报告会话身份无效")
    report_progress("report", "本机统计已提交，正在核对原生掩膜与概率图并整理优先复核点")
    async with runtime.lock, runtime.executors[case_id].bridge.locked():
        brief = await anyio.to_thread.run_sync(lambda: case_trust(runtime, case_id, token, compute=True))
    answer = result["reply"] + "\n" + review_advice(brief)
    if mode == "dual":
        async with BudgetedMaaS(model_config(PANGU), ledger) as narrator:
            try:
                answer += "\n" + await _explain(narrator, "以约200字撰写政务灾情初筛快报。", [], brief)
            except LLMError as exc:
                answer += f"\n盘古快报尚未生成（{exc.code}）。"
    return {"answer": answer, "session": token, "status": "submitted"}
