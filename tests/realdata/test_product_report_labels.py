"""Verify the screen and print presentation against saved, real case receipts."""

import json
import os
import re
import time
from html import escape
from pathlib import Path

import httpx
import pytest

from ddagent.config import load_gateway
from ddagent.gateway.evidence import signed_url
from ddagent.hashing import sha256_bytes
from ddagent.product.conversation import loopback_origin

pytestmark = pytest.mark.realdata


@pytest.mark.parametrize("index", [0, 1])
def test_screen_and_print_use_the_recorded_labels(index):
    path = os.environ.get("DDA_N08_PRESENTATION_PLAN")
    if not path:
        pytest.skip("requires two archived real development reports and their loopback gateway")
    plan = json.loads(Path(path).read_bytes())
    case = plan["cases"][index]
    origin = loopback_origin(plan["origin"])
    config = load_gateway(plan["config"])
    attempt = Path(case["attempt"])
    token = json.loads((attempt / "session.json").read_bytes())["session"]
    report_bytes = (attempt / "evidence/receipt.json").read_bytes()
    assert sha256_bytes(report_bytes) == case["receipt_sha256"]
    report = json.loads(report_bytes)
    assert report["case_id"] == case["case_id"] and report["demo_xbd"] is True
    assert len(report["measurements"]) == 7 and report["complete"]
    summary = report["summary"] or "本次未生成模型说明"
    with httpx.Client(trust_env=False) as http:
        for printing in (False, True):
            route = f"/reports/{token}" + ("/print" if printing else "")
            response = http.get(origin + signed_url(config, route, int(time.time()) + 120))
            assert response.status_code == 200
            page = response.text
            assert page.count("<section><h3>模型生成</h3>") == 1
            assert f"<h3>模型生成</h3><p>{escape(summary, quote=False)}</p>" in page
            for stat in report["measurements"].values():
                step, field = stat["ref"].split(".")
                label = f"步骤 {int(step[2:])} · {'面积' if field == 'area_m2' else '计数'}回执"
                if printing:
                    assert f'<span class="ref">{label}</span>' in page
                else:
                    raw = f'{stat["ref"]} · {stat["file"]}'
                    assert f'<summary title="{raw}">{label}</summary><code class="ref">{raw}</code>' in page
            labels = {"receipt.json": ("统计回执 JSON", "receipt.json", case["receipt_sha256"])}
            for handle, item in report["files"].items():
                if handle.endswith(".mask_path"):
                    label = "损毁掩膜 PNG"
                else:
                    stat, = [r for r in report["measurements"].values() if r["file"] == handle]
                    label = f"等级 {stat['classes'][0]} 矢量 GeoJSON"
                labels[item["download"]] = label, handle, item["sha256"]
            for filename, (label, handle, sha) in labels.items():
                name = f"<b>{label}</b>" if printing else (
                    rf'<a href="/reports/[^"/]+/{re.escape(filename)}\?[^"]+" download>{label}</a>')
                assert re.search(name + re.escape(f"<small>{handle}</small><code>{sha}</code>"), page)
