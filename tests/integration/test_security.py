"""Actual loopback authentication, scope and signed download attack cases."""

import hashlib
import hmac
import json
import time
from pathlib import Path

import httpx
import pytest

from ddagent.hashing import canonical_json

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}
pytestmark = pytest.mark.anyio


async def test_real_http_authentication_and_peer_source(gateway_process):
    g = gateway_process
    async with httpx.AsyncClient(base_url=g.url, trust_env=False) as client:
        assert (await client.get("/healthz")).status_code == 200
        for path in ("/mcp", "/admin/sessions"):
            for header in (None, "Bearer wrong", "Basic invalid", (g.admin if path == "/mcp" else g.agent)["Authorization"]):
                response = await client.post(path, headers={} if header is None else {"Authorization": header}, json={})
                assert response.status_code == 401
        # Production CLI disables proxy_headers. Remote-looking forwarded values
        # cannot override the actual loopback peer in either direction.
        response = await client.post("/admin/sessions", headers={**g.admin, "X-Forwarded-For": "203.0.113.2",
            "Forwarded": "for=203.0.113.2"}, json={"run_id": "auth-real", "task_id": "synthetic_0_task0", "group": "G2"})
        assert response.status_code == 201
        # Bind a genuine non-127.0.0.1 peer, still on the local /8 loopback.
        transport = httpx.AsyncHTTPTransport(local_address="127.0.0.2", trust_env=False)
        async with httpx.AsyncClient(base_url=g.url, transport=transport, trust_env=False) as remote:
            for forwarded in ({}, {"X-Forwarded-For": "127.0.0.1", "Forwarded": "for=127.0.0.1"}):
                response = await remote.post("/admin/sessions", headers={**g.admin, **forwarded}, json={})
                assert response.status_code == 403
    text = (g.root / "server.log").read_text(encoding="utf-8")
    assert all(g.env[name] not in text for name in ("DDA_AGENT_TOKEN", "DDA_ADMIN_TOKEN", "DDA_SIGNING_SECRET"))


@pytest.mark.parametrize("group", ["G1", "G2", "G3"])
async def test_raw_paths_nested_values_and_cross_session_handles(isolation_client, group):
    c = isolation_client
    source = await c.create("security-source", group=group)
    target = await c.create("security-target", group=group)
    mask = (await c.call(source, "seg_building_damage", **SEG))["result"]["mask_path"]
    before = (c.scopes[source] / "calls.jsonl").read_bytes()
    attacks = ("..", "../outside.tif", "..\\outside.tif", "/etc/passwd", "C:\\synthetic\\mask.tif",
               "https://example.invalid/a.tif", "file:///synthetic.tif", "@s0/../../mask.tif", mask,
               f"{source}:{mask}", f"@{source}.s0.mask_path")
    for value in attacks:
        obs = await c.call(target, "ras_area", mask_path=value, pixel_size_m=.3, classes=[3])
        assert obs["status"] == "rejected" and obs["error"]["code"] == "E-05"
        row = c.calls(target)[-1]
        assert not row["executed"] and row["outputs"] == [] and row["resolved_args"] is None
        assert any(e["check"] == "S0" for e in row["guard_events"])
    for value in ("../escape", "C:/private", "https://example.invalid"):
        obs = await c.call(target, "task_submit_answer", answer={"area": None, "extra": {"key": [value]}},
                           evidence={"area": "reason:synthetic"})
        assert obs["error"]["code"] == "E-05"
    assert (await c.call(target, "ledger_list_artifacts"))["result"]["artifacts"] == []
    assert (c.scopes[source] / "calls.jsonl").read_bytes() == before
    assert (await c.call(target, "calc_div", a=2, b=1))["status"] == "ok"


async def test_utf8_argument_budget_is_enforced_before_normalization(isolation_client):
    c = isolation_client
    token = await c.create("security-size")
    for text in ("x" * 1048576, "汉" * 350000):
        args = {"session": token, "answer": {"area": None, "note": text}, "evidence": {"area": "reason:synthetic"}}
        assert len(canonical_json(args).encode("utf-8")) > 1048576
        obs = await c.call(token, "task_submit_answer", **{k: v for k, v in args.items() if k != "session"})
        assert obs["status"] == "rejected" and obs["error"]["code"] == "E-01"
        row = c.calls(token)[-1]
        assert row["llm_raw_args"] == {} and not row["executed"] and row["outputs"] == []
        assert row["guard_events"][0]["check"] == "P1"
    assert not (c.scopes[token] / "submits.jsonl").exists()
    assert (await c.call(token, "calc_div", a=2, b=1))["status"] == "ok"


def signed(gateway, path, exp=None):
    exp = int(time.time()) + 60 if exp is None else exp
    key = gateway.env["DDA_SIGNING_SECRET"].encode()
    sig = hmac.new(key, f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{path}?exp={exp}&sig={sig}"


async def test_signed_artifacts_require_committed_receipts_and_intact_bytes(isolation_client, directory_alias):
    c, g = isolation_client, isolation_client.gateway
    token = await c.create("security-download", group="G3")
    seg = await c.call(token, "seg_building_damage", **SEG)
    area = await c.call(token, "ras_area", mask_path=seg["result"]["mask_path"], classes=[3], pixel_size_m=.3)
    obs = await c.call(token, "task_submit_answer", answer={"area": area["result"]["area_m2"]},
                       evidence={"area": "@s1.area_m2"})
    assert obs["result"]["verdict"] == "accepted"
    page_url = obs["result"]["evidence_url"]
    other = await c.create("security-other", group="G3")
    # Both sessions eventually own the same textual handle, proving HMAC binds
    # the scope instead of accidentally exposing another session's artifact.
    await c.call(other, "seg_building_damage", **SEG)
    await c.call(other, "task_submit_answer", answer={"area": None}, evidence={"area": "reason:synthetic"})
    path = f"/artifacts/{token}/@s0.mask_path"
    url = signed(g, path)
    async with httpx.AsyncClient(base_url=g.url, trust_env=False) as client:
        page = await client.get(page_url)
        assert page.status_code == 200 and "Built with DINOv3" in page.text
        response = await client.get(url)
        assert response.status_code == 200 and response.content
        original = response.content
        for attack in (url.replace("sig=", "sig=0"), url.replace(token, other), path,
                       signed(g, path, int(time.time()) - 1), url + "&exp=1", url + "&sig=" + "0" * 64,
                       page_url.replace(token, other), page_url.replace("sig=", "sig=0")):
            assert (await client.get(attack)).status_code == 403
        # Physically present files are not enough: only ledger/downloads entries
        # may be served, including when the test signs the malicious request.
        private = c.scopes[token] / "evidence/unregistered.png"
        private.write_bytes(b"synthetic unregistered data")
        for handle in ("unregistered.png", "session.json", "@s99.mask_path"):
            assert (await client.get(signed(g, f"/artifacts/{token}/{handle}"))).status_code == 404
        artifact = json.loads((c.scopes[token] / "ledger.json").read_text(encoding="utf-8"))[0]
        mask_path = Path(artifact["path"])
        before = mask_path.read_bytes()
        mask_path.write_bytes(b"tampered synthetic file")
        assert (await client.get(url)).status_code == 404
        mask_path.write_bytes(before)
        assert (await client.get(url)).content == original
        # A registered path redirected through a directory alias is refused even
        # if the target contains bytes matching the recorded hash.
        parent = mask_path.parent
        saved = parent.with_name(parent.name + "-saved")
        assert saved.resolve().is_relative_to(c.scopes[token].resolve())
        parent.rename(saved)
        try:
            directory_alias(parent, saved)
            assert (await client.get(url)).status_code == 404
        finally:
            # rmdir removes only the directory link itself on both platforms.
            if parent.is_symlink():
                parent.unlink()
            else:
                parent.rmdir()
            saved.rename(parent)
        assert (await client.get(url)).content == original
