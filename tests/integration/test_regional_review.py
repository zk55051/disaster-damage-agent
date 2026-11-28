"""Exercise the real local review routes with invented report sources."""

import asyncio
import io
import json
import re
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import anyio
import httpx
import numpy as np
import pytest
from PIL import Image
from rasterio.features import shapes
from starlette.applications import Starlette

from ddagent.config import load_gateway
from ddagent.data.io import json_bytes
from ddagent.gateway.evidence import signed_url
from ddagent.hashing import sha256_bytes
from ddagent.product import accuracy
from ddagent.product.report import LEVELS
from ddagent.product.report_http import report_routes

BASE = Path(__file__).resolve().parents[2]
ORIGIN = "http://127.0.0.1"


def synthetic(root, token, cfg, georeferenced=False):
    root.mkdir()
    evidence = root / "evidence"
    evidence.mkdir()
    mask = np.array([[1, 1, 2, 2], [0, 0, 0, 0], [3, 0, 0, 0]], dtype="uint8")
    source = root / "input.png"
    Image.fromarray(np.repeat(mask[:, :, None], 3, axis=2)).save(source)
    inputs = [
        SimpleNamespace(role=k, sha256=sha256_bytes(source.read_bytes()), abs_path=str(source))
        for k in ("pre_image", "post_image")
    ]
    measurements, files, downloads = {}, {}, {}

    def publish(name, data):
        path = evidence / name
        path.write_bytes(data)
        sha = sha256_bytes(data)
        downloads[name] = {"filename": name, "sha256": sha}
        files[name] = {"download": name, "sha256": sha, "step": 1}
        return sha

    from affine import Affine
    from rasterio.io import MemoryFile

    transform = Affine.identity()
    if georeferenced:
        transform = Affine.translation(500000, 6100000) * Affine.scale(0.5, -0.5)
        mask_name = "mask.tif"
        with MemoryFile() as memory:
            with memory.open(
                driver="GTiff",
                width=4,
                height=3,
                count=1,
                crs="EPSG:32628",
                transform=transform,
                dtype="uint8",
            ) as dataset:
                dataset.write(mask, 1)
            mask_bytes = memory.read()
    else:
        mask_name = "mask.png"
        buf = io.BytesIO()
        Image.fromarray(mask).save(buf, format="PNG")
        mask_bytes = buf.getvalue()
    mask_sha = publish(mask_name, mask_bytes)
    for code in (1, 2, 3):
        features = [
            {
                "type": "Feature",
                "properties": {"class": code, "pixel_count": int((mask == code).sum())},
                "geometry": geom,
            }
            for geom, _ in shapes(mask, mask=mask == code, transform=transform)
        ]
        name = f"level-{code}.geojson"
        sha = publish(name, json_bytes({"type": "FeatureCollection", "features": features}))
        for suffix, tool, file, value, digest in [
            ("count", "ras.vectorize", name, len(features), sha),
            ("area_m2", "ras.area", mask_name, int((mask == code).sum()) * 0.25, mask_sha),
        ]:
            measurements[f"level_{code}_{suffix}"] = {
                "tool": tool,
                "ref": "@s1.value",
                "file": file,
                "classes": [code],
                "value": value,
                "sha256": digest,
            }
    measurements["total_damaged_area_m2"] = {
        **measurements["level_2_area_m2"],
        "classes": [2, 3],
        "value": 0.75,
    }
    registry = json.loads(accuracy.SUMMARY.read_bytes())
    case = "case-" + token
    report = {
        "complete": True,
        "case_id": case,
        "name": "合成案例",
        "gsd_m": 0.5,
        "source": "合成",
        "levels": LEVELS,
        "write_failed": False,
        "demo_xbd": False,
        "created_at": "2026-01-01T00:00:00Z",
        "measurements": measurements,
        "files": files.copy(),
        "inputs": {i.role: i.sha256 for i in inputs},
        "pictures": {},
        "trips": None,
        "summary": "",
        "audit": [],
        "weight_sha256": registry["weight_sha256"],
        "dora_commit": registry["dora_commit"],
    }
    publish("receipt.json", json_bytes(report))
    (root / "ledger.json").write_bytes(
        json_bytes([{"handle": key, "sha256": value["sha256"]} for key, value in report["files"].items()])
    )
    (evidence / "downloads.json").write_bytes(json_bytes(downloads))
    session = SimpleNamespace(
        profile="base", group="DEMO", session=token, task_id=case + "_task0", state="closed"
    )
    return SimpleNamespace(
        directory=lambda _: root,
        get=lambda _: session,
        locks={token: anyio.Lock()},
        paths=SimpleNamespace(data_public=root),
        inputs={token: inputs},
        submits={token: [SimpleNamespace(verdict="accepted")]},
    )


def form(text):
    return {
        key: unescape(value)
        for key, value in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', text)
    }


@pytest.mark.anyio
async def test_local_review_lifecycle(tmp_path, monkeypatch):
    import time

    cfg = load_gateway(BASE / "configs/gateway.product.example.yaml")
    for key, value in (
        (cfg.auth.agent_token_env, "a"),
        (cfg.auth.admin_token_env, "b"),
        (cfg.auth.signing_secret_env, "c"),
    ):
        monkeypatch.setenv(key, value * 40)
    stores = {t: synthetic(tmp_path / t, t, cfg, georeferenced=t == "second") for t in ("first", "second")}
    derived = tmp_path / "derived"
    derived.mkdir()
    app = Starlette(routes=report_routes(cfg, stores.get, derived_root=derived))

    def url(token, suffix=""):
        return signed_url(cfg, "/reports/" + token + suffix, int(time.time()) + 600)

    originals = {p: p.read_bytes() for t in stores for p in (tmp_path / t).rglob("*") if p.is_file()}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1234)), base_url=ORIGIN
    ) as client:
        before = await client.get(url("first", "/review-summary.json"))
        assert before.status_code == 200 and before.json()["status"] == "未复核"
        first_page = (await client.get(url("first"))).text
        stale_pdf = unescape(re.search(r'href="([^"]+/report\.pdf\?[^"]+)"', first_page)[1])
        link = url("first", "/review")
        page = await client.get(link)
        assert "授权本机浏览器" in page.text
        pair = re.search(r"--pair ([0-9a-f]{16})", page.text)[1]
        assert (await client.post("/reviews/pair/" + pair)).status_code == 403
        assert (
            await client.post("/reviews/pair/" + pair, headers={"Authorization": "Bearer " + "b" * 40})
        ).status_code == 200
        page = await client.get(link)
        assert page.text.count("data:image/png;base64,") == 2
        assert (await client.get(link, headers={"cf-connecting-ip": "127.0.0.1"})).status_code == 403
        assert (await client.get(link, headers={"Host": "wrong.invalid"})).status_code == 403
        fields = {**form(page.text), "decision": "1", "note": "<说明>", "reviewer": "合成操作"}
        origin = {"Origin": ORIGIN}
        assert (await client.post(url("second", "/review"), data=fields, headers=origin)).status_code == 403
        assert (await client.post(link, data=fields)).status_code == 403
        assert (
            await client.post(link, data={**fields, "source": "0" * 64}, headers=origin)
        ).status_code == 409
        assert (
            await client.post(link, data={**fields, "region": "../other"}, headers=origin)
        ).status_code >= 400
        assert (
            await client.post(link, data={**fields, "note": "a" * 501}, headers=origin)
        ).status_code >= 400
        assert (
            await client.post(link, data={**fields, "note": fields["csrf"]}, headers=origin)
        ).status_code >= 400
        for _ in range(2):
            assert (await client.post(link, data=fields, headers=origin)).status_code == 303
        assert (
            await client.post(link, data={**fields, "request_id": "f" * 32}, headers=origin)
        ).status_code == 409
        data = (await client.get(url("first", "/review-summary.json"))).json()
        assert data["revision"] == 1 and data["status"] == "部分复核"
        partial = (await client.get(url("first"))).text
        assert "部分复核" in partial and "&lt;说明&gt;" in partial and "<说明>" not in partial
        assert (await client.get(stale_pdf)).status_code == 409
        assert data["levels"]["1"] == {"area_m2": 1, "pixels": 4, "regions": 2}
        assert data["total_damaged_area_m2"] == 0.25 and data["coverage"]["graded_damaged"]["pixels"] == 2
        for key, decision in (("3-0", "unknown"), ("1-0", "confirm"), ("3-0", "2")):
            page = await client.get(link + "&list=all&region=" + key)
            update = {**fields, **form(page.text), "decision": decision}
            assert (await client.post(link, data=update, headers=origin)).status_code == 303
            result = await client.get(url("first", "/review-summary.json"))
            assert result.headers["x-content-sha256"] == sha256_bytes(result.content)
            if decision == "unknown":
                assert result.json()["coverage"]["unknown"]["count"] == 1
        assert result.json()["status"] == "全部复核" and result.json()["revision"] == 4
        assert result.json()["levels"]["2"]["pixels"] == 1
        finished = await client.get(url("first"))
        assert "全部复核" in finished.text and "瓦片 bootstrap" in finished.text
        assert (await client.get(url("first", "/print"))).text.count("全部复核") == 1
        current = {**fields, **form((await client.get(link + "&list=all&region=2-0")).text)}
        attempts = await asyncio.gather(
            client.post(link, data=current, headers=origin),
            client.post(link, data={**current, "request_id": "0" * 32}, headers=origin),
        )
        assert sorted(r.status_code for r in attempts) == [303, 409]
        projected = (await client.get(url("second", "/review-summary.json"))).json()
        assert projected["revision"] == 0 and projected["levels"]["3"]["pixels"] == 1
        broken = tmp_path / "changed.json"
        broken.write_bytes(b"{}")
        monkeypatch.setattr(accuracy, "SUMMARY", broken)
        assert "精度汇总不可用" in (await client.get(url("first"))).text
    assert all(p.read_bytes() == v for p, v in originals.items())
    journals = list(derived.glob("*/reviews.jsonl"))
    assert len(journals) == 1 and len(journals[0].read_bytes().splitlines()) == 5
    cfg_routes = (BASE / "deploy/cloudflared/config.example.yml").read_text(encoding="utf-8")
    assert "^/(mcp|healthz|evidence|artifacts)" in cfg_routes and "http_status:404" in cfg_routes
