"""Audit a single live same-case workbench response without publishing its capability URLs."""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from ddagent.gateway.schema_profiles import WORKFLOW_TOOLS
from ddagent.product.conversation import REPORT_FIELDS, _ReceiptLinks
from ddagent.product.maas import ONE_YUAN, RATES


def usage(runtime: Path, since=0):
    path = runtime / "n18-maas-usage.sqlite3"
    if not path.is_file():
        return {"last_id": 0, "requests": [], "total_reserved_or_settled_cny": 0.0}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        last, total = db.execute("SELECT max(id),coalesce(sum(debit),0) FROM requests").fetchone()
        rows = db.execute("SELECT id,model,debit,input_tokens,output_tokens FROM requests WHERE id>? "
                          "ORDER BY id", (since,)).fetchall()
        requests = []
        for row_id, model, debit, input_tokens, output_tokens in rows:
            if model not in RATES:
                raise ValueError("费用记录包含未登记模型")
            req = {"request": row_id, "model": model, "charged_or_reserved_cny": debit / ONE_YUAN,
                   "input_tokens": input_tokens, "output_tokens": output_tokens}
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='errors' AND type='table'").fetchone():
                error = db.execute("SELECT code FROM errors WHERE request_id=?", (row_id,)).fetchone()
                if error:
                    req["model_error_code"] = safe_error(error[0])
            requests.append(req)
    return {"last_id": last or 0, "requests": requests, "total_reserved_or_settled_cny": total / ONE_YUAN}


def attempts(runtime, case_id):
    if not re.fullmatch("case-[a-f0-9]{32}", case_id):
        raise ValueError("无效案例")
    return {p.parent for p in (runtime / "cases" / case_id / "runs").glob(f"*/{case_id}_task0/*/session.json")}


def safe_error(code):
    allowed = {"invalid_case_open", "n18_budget_limit", "deadline", "timeout", "connection", "invalid_reasoning_content"}
    return code if isinstance(code, str) and (code in allowed or re.fullmatch("http_[1-5][0-9]{2}", code)) else "provider_error"


def call_summary(attempt):
    path = attempt / "calls.jsonl"
    calls = [json.loads(line) for line in path.read_bytes().splitlines()] if path.exists() else []
    counts = Counter(c["tool_alias"] for c in calls)
    codes = sorted({c["error"]["code"] for c in calls if c.get("error")})
    if set(counts) - WORKFLOW_TOOLS or any(not re.fullmatch(r"E-\d\d", code) for code in codes):
        raise ValueError("工具集合或错误码不符")
    return calls, {"tool_counts": dict(counts), "tool_error_codes": codes,
                   "unsuccessful_steps": sum(c["status"] != "SUCCEEDED" for c in calls)}


def verify_report(client, origin, url, case_id, attempt):
    session = json.loads((attempt / "session.json").read_bytes())
    path = "/reports/" + session["session"]
    address = urlsplit(urljoin(origin + "/", url))
    if address.scheme + "://" + address.netloc != origin or address.path != path:
        raise ValueError("异源或非同一会话的报告地址")
    page = client.get(address.geturl())
    page.raise_for_status()
    parser = _ReceiptLinks()
    parser.feed(page.text)
    links = {}
    for target in parser.links:
        link = urlsplit(urljoin(address.geturl(), target))
        if link.scheme + "://" + link.netloc == origin and link.path.startswith(path + "/"):
            links[link.path[len(path) + 1:]] = link.geturl()

    def download(leaf, expected=None):
        result = client.get(links[leaf])
        result.raise_for_status()
        digest = hashlib.sha256(result.content).hexdigest()
        if digest != result.headers.get("X-Content-SHA256") or (expected and digest != expected):
            raise ValueError("下载文件哈希不一致")
        return digest, result.content

    receipt_hash, raw = download("receipt.json", hashlib.sha256((attempt / "evidence/receipt.json").read_bytes()).hexdigest())
    receipt = json.loads(raw)
    if receipt["case_id"] != case_id or not receipt["complete"] or receipt["write_failed"]:
        raise ValueError("同案完整报告核验失败")
    calls, summary = call_summary(attempt)
    if set(summary["tool_counts"]) != WORKFLOW_TOOLS:
        raise ValueError("工具集合或错误码不符")
    if any(c["status"] != "SUCCEEDED" for c in calls):
        raise ValueError("工具链中有未成功的步骤")
    by_step = {c["step_idx"]: c for c in calls}
    submit = json.loads((attempt / "submits.jsonl").read_bytes().splitlines()[-1])
    if submit["verdict"] != "accepted" or submit["submitted_by"] != "agent":
        raise ValueError("本案缺少 Agent 的已受理提交")
    measures, artifacts = {}, {"receipt.json": receipt_hash}
    for name in REPORT_FIELDS:
        row = receipt["measurements"][name]
        ref = re.fullmatch(r"@s(\d+)\.(area_m2|count)", row["ref"])
        if not ref or submit["evidence"].get(name) != row["ref"]:
            raise ValueError("证据引用与提交不符")
        step = by_step[int(ref[1])]
        if step["tool"] != row["tool"] or step["raw_output"][ref[2]] != row["value"]:
            raise ValueError("七项数字与原步骤不符")
        artifact = receipt["files"][row["file"]]
        leaf = artifact["download"]
        if artifact["sha256"] != row["sha256"]:
            raise ValueError("测量产物哈希不符")
        if leaf not in artifacts:
            artifacts[leaf] = download(leaf, row["sha256"])[0]
        measures[name] = {"value": row["value"], "ref": row["ref"], "tool": step["tool_alias"]}
    return {"receipt_sha256": receipt_hash, "measurements": measures, "verdict": submit["verdict"],
            **summary, "download_sha256": artifacts}
