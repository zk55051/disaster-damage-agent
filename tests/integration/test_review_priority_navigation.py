"""Exercise the signed review form, independent candidate map and committed progress."""

import re
import secrets
import time
from html import unescape

import httpx
import numpy as np
import pytest
from starlette.applications import Starlette

from ddagent.config import load_gateway
from ddagent.gateway.evidence import signed_url
from ddagent.product import confidence
from ddagent.product.report_http import report_routes
from tests.integration.test_regional_review import BASE, ORIGIN, form, synthetic


def priority_case(folder, token, cfg):
    mask = np.zeros((72, 80), dtype=np.uint8)
    probabilities = np.zeros((4, *mask.shape), dtype=np.float32)
    probabilities[0] = 1
    for index, (level, score) in enumerate(((3, .77), (2, .64), (1, .86), (2, .58), (3, .70), (1, .61))):
        x, y = 3+index % 3 * 23, 5+index // 3 * 19
        footprint = np.s_[y:y+8, x:x+11]
        mask[footprint] = level
        probabilities[(0, *footprint)] = 1-score
        probabilities[(level, *footprint)] = score
    probabilities[0, 55:62, 60:67] = .6
    probabilities[1, 55:62, 60:67] = .4
    store = synthetic(folder, token, cfg, mask=mask, with_case=True)
    confidence.publish_probabilities(store.case, confidence.confidence_identity(store.case), probabilities, "cpu")
    return store


@pytest.mark.anyio
async def test_committed_priority_navigation_and_read_only_missed_candidates(tmp_path, monkeypatch):
    cfg = load_gateway(BASE / "configs/gateway.product.example.yaml")
    admin = secrets.token_hex(24)
    for env in (cfg.auth.admin_token_env, cfg.auth.agent_token_env, cfg.auth.signing_secret_env):
        monkeypatch.setenv(env, admin if env == cfg.auth.admin_token_env else secrets.token_hex(24))
    token = secrets.token_hex(16)
    store = priority_case(tmp_path / "case", token, cfg)
    derived = tmp_path / "derived"
    derived.mkdir()
    app = Starlette(routes=report_routes(cfg, {token: store}.get, derived_root=derived))
    expiration = int(time.time()) + 600
    url = signed_url(cfg, f"/reports/{token}/review", expiration)
    summary_url = signed_url(cfg, f"/reports/{token}/review-summary.json", expiration)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1000)),
                                 base_url=ORIGIN) as client:
        pairing = await client.get(url)
        pair = re.search(r"--pair ([0-9a-f]{16})", pairing.text)[1]
        assert (await client.post("/reviews/pair/" + pair, headers={"Authorization": "Bearer " + admin})).is_success
        page = await client.get(url)
        assert page.status_code == 200
        ordered = re.findall(r"list=all&amp;region=([\d-]+)", page.text)
        assert len(ordered) == 6 and form(page.text)["region"] == ordered[0]
        assert 'id="progressCount">0 / 6' in page.text
        assert page.text.count("data:image/jpeg;base64,") == 1
        nonce = re.search(r'<script nonce="([^"]+)">', page.text)[1]
        assert f"script-src 'nonce-{nonce}'" in page.headers["content-security-policy"]

        before = (await client.get(summary_url)).json()
        candidate = await client.get(url + "&candidate=missed-1")
        assert candidate.status_code == 200 and "平均前景残差" in candidate.text
        assert candidate.text.count("data:image/png;base64,") == 2
        assert candidate.text.count("data:image/jpeg;base64,") == 1 and 'id="reviewForm"' not in candidate.text
        assert (await client.get(summary_url)).json() == before
        assert (await client.get(url + "&candidate=missed-2")).status_code == 409

        action = unescape(re.search(r'<form id="reviewForm" action="([^"]+)"', page.text)[1])
        fields = {**form(page.text), "decision": "3", "note": "", "reviewer": ""}
        saved = await client.post(action, data=fields, headers={"Origin": ORIGIN})
        assert saved.status_code == 303 and saved.headers["location"].endswith("&region=" + ordered[1])
        next_page = await client.get(saved.headers["location"])
        assert 'id="progressCount">1 / 6' in next_page.text and form(next_page.text)["region"] == ordered[1]
        stale = await client.post(action, data={**fields, "request_id": secrets.token_hex(16)}, headers={"Origin": ORIGIN})
        assert stale.status_code == 409
        assert (await client.get(summary_url)).json()["revision"] == 1
        assert (await client.post(action, data={**fields, **form(next_page.text), "region": "missed-1"},
                                  headers={"Origin": ORIGIN})).status_code >= 400
        assert (await client.get(summary_url)).json()["revision"] == 1
