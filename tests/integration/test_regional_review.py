"""Exercise the real local review routes with invented report sources."""

import asyncio
import io
import json
import re
import time
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import anyio
import httpx
import numpy as np
import pytest
from PIL import Image
from rasterio.features import geometry_mask, shapes
from starlette.applications import Starlette

from ddagent.config import load_gateway
from ddagent.data.io import json_bytes
from ddagent.gateway.evidence import signed_url
from ddagent.hashing import sha256_bytes
from ddagent.product import accuracy, confidence, health
from ddagent.product.cases import WEIGHT
from ddagent.product.report import LEVELS
from ddagent.product.report_http import report_routes
from tests.integration import test_case_residency as residency

BASE = Path(__file__).resolve().parents[2]
ORIGIN = "http://127.0.0.1"
product_cases = residency.product_cases


def synthetic(root, token, cfg, georeferenced=False, *, mask=None, with_case=False):
    root.mkdir()
    evidence = root / "evidence"
    evidence.mkdir()
    if mask is None:
        mask = np.array([[1, 1, 2, 2], [0, 0, 0, 0], [3, 0, 0, 0]], dtype="uint8")
    source = root / "input.png"
    Image.fromarray(np.repeat(mask[:, :, None], 3, axis=2)).save(source)
    inputs = [
        SimpleNamespace(role=k, sha256=sha256_bytes(source.read_bytes()), abs_path=str(source))
        for k in ("pre_image", "post_image")
    ]
    public = root
    weight_sha = json.loads(accuracy.SUMMARY.read_bytes())["weight_sha256"]
    if with_case:
        public = root / "public"
        (public / "images").mkdir(parents=True)
        (public / "checkpoints").mkdir()
        weight = public / "checkpoints" / WEIGHT
        weight.write_bytes(b"synthetic review model")
        weight_sha = sha256_bytes(weight.read_bytes())
        for offset, entry in enumerate(inputs):
            target = public / "images" / (entry.role + ".png")
            Image.fromarray(np.repeat((mask + offset * 100)[:, :, None], 3, axis=2)).save(target)
            entry.abs_path, entry.sha256 = str(target), sha256_bytes(target.read_bytes())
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
                "properties": {"class": code, "pixel_count": int(geometry_mask(
                    [geom], out_shape=mask.shape, transform=transform, invert=True).sum())},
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
        "value": float(np.count_nonzero(mask >= 2) * .25),
    }
    registry = json.loads(accuracy.SUMMARY.read_bytes())
    case = "case-" + token
    report = {
        "schema": "case-report-v1",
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
        "weight_sha256": weight_sha,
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
    store = SimpleNamespace(
        directory=lambda _: root,
        get=lambda _: session,
        locks={token: anyio.Lock()},
        paths=SimpleNamespace(data_public=public),
        inputs={token: inputs},
        submits={token: [SimpleNamespace(verdict="accepted")]},
    )
    if with_case:
        store.case = SimpleNamespace(public_root=public, case_id=case, weight_sha256=weight_sha,
                                     manifest_sha256="synthetic-manifest", pre_rel="pre_image.png",
                                     post_rel="post_image.png")
    return store


def form(text):
    return {
        key: unescape(value)
        for key, value in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', text)
    }


@pytest.mark.anyio
async def test_local_review_lifecycle(tmp_path, monkeypatch):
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


@pytest.mark.anyio
async def test_report_and_review_follow_offline_health_and_probability_sidecars(tmp_path, monkeypatch):
    from ddagent.product.fields import display_number

    cfg = load_gateway(BASE / "configs/gateway.product.example.yaml")
    for env, letter in ((cfg.auth.agent_token_env, "a"), (cfg.auth.admin_token_env, "b"),
                        (cfg.auth.signing_secret_env, "c")):
        monkeypatch.setenv(env, letter * 40)
    token = "1" * 32
    mask = np.array([[1, 0, 2, 2, 0, 3, 0, 2, 0, 3, 0, 2, 0, 3, 0, 2]], dtype=np.uint8)
    root = tmp_path / "attempt"
    store = synthetic(root, token, cfg, mask=mask, with_case=True)
    app = Starlette(routes=report_routes(cfg, {token: store}.get))
    expiry = int(time.time()) + 600
    url = signed_url(cfg, "/reports/" + token, expiry)
    receipt_url = signed_url(cfg, f"/reports/{token}/receipt.json", expiry)
    review_url = signed_url(cfg, f"/reports/{token}/review", expiry)
    print_url = signed_url(cfg, f"/reports/{token}/print", expiry)
    receipt_bytes = (root / "evidence/receipt.json").read_bytes()
    stats = json.loads(receipt_bytes)["measurements"]
    ordered_keys = ["total_damaged_area_m2", *(f"level_{n}_{key}" for n in (1, 2, 3)
                                               for key in ("count", "area_m2"))]
    expected_seven = [display_number(stats[key]["value"]) for key in ordered_keys]

    def pdf_link(page):
        return unescape(re.search(r'href="([^"]+/report\.pdf\?[^"]+)"', page)[1])

    def numbers(page):
        return re.findall(r'class="number">([^<]+)', page)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1234)),
                                 base_url=ORIGIN) as client:
        old_page = await client.get(url)
        assert old_page.status_code == 200
        assert "未做体检" in old_page.text and "可信度计算中" in old_page.text
        assert numbers(old_page.text) == expected_seven
        observation = dict(features=json.loads(health.REFERENCE.read_bytes())["median"],
                           pixel_sha256="synthetic", cloud_fraction=.10)
        card = health.assess(observation, observation, .5)
        (root / health.SIDECAR).write_bytes(json_bytes(dict(
            card, case_id=store.case.case_id, manifest_sha256=store.case.manifest_sha256)))
        yellow = await client.get(url)
        assert "影像体检 · 黄灯" in yellow.text and "疑似云雾占比 10.00%" in yellow.text
        assert "优先人工复核" in yellow.text and "可信度计算中" in yellow.text
        assert numbers(yellow.text) == expected_seven
        assert pdf_link(old_page.text) != pdf_link(yellow.text)
        assert (await client.get(pdf_link(old_page.text))).status_code == 409

        columns = np.array([.5, 1, .625, .625, 1, .625, 1, .5625, 1, .75, 1, .875, 1, .9375, 1, .6875])
        predictions = np.broadcast_to((1-columns)/3, (4, *mask.shape)).astype(np.float32)
        predictions[mask[0], 0, np.arange(mask.size)] = columns
        confidence.publish_probabilities(store.case, confidence.confidence_identity(store.case), predictions, "cpu")
        final = await client.get(url)
        printable = await client.get(print_url)
        assert pdf_link(yellow.text) != pdf_link(final.text)
        assert (await client.get(pdf_link(yellow.text))).status_code == 409
        first_five = ["2-1", "2-0", "3-0", "2-3", "3-1"]
        for page in (final, printable):
            assert page.status_code == 200
            assert numbers(page.text) == expected_seven
            assert "未做体检" not in page.text and "可信度计算中" not in page.text
            assert "不等于准确率" in page.text
            assert re.findall(r'alt="灾前 · 区域 ([\d-]+)"', page.text) == first_five
            assert re.findall(r'alt="灾后 · 区域 ([\d-]+)"', page.text) == first_five
            images = re.findall(r'<img src="data:image/png;base64,([^"]+)"', page.text)
            assert len(images) == 10 and all(x != y for x, y in zip(images[::2], images[1::2], strict=True))
        downloaded = await client.get(receipt_url)
        assert downloaded.content == receipt_bytes and downloaded.headers["X-Content-SHA256"] == sha256_bytes(receipt_bytes)

        pairing = await client.get(review_url)
        pair = re.search(r"--pair ([0-9a-f]{16})", pairing.text)[1]
        assert (await client.post("/reviews/pair/" + pair, headers={"Authorization": "Bearer " + "b"*40})).is_success
        page = await client.get(review_url)
        assert page.status_code == 200 and "同分时大区域优先" in page.text
        assert re.findall(r'list=all&amp;region=([\d-]+)', page.text) == ["1-0", *first_five, "2-2", "3-2"]
        assert "0.50 · 低" in page.text and "0.75 · 中" in page.text and "0.94 · 高" in page.text
        assert page.text.count("data:image/png;base64,") == 2


@pytest.mark.anyio
async def test_five_product_tools_operate_without_intake_or_confidence_computation(product_cases, monkeypatch):
    runtime, (case, _, _) = product_cases
    for env in (runtime.config.auth.admin_token_env, runtime.config.auth.agent_token_env,
                runtime.config.auth.signing_secret_env):
        monkeypatch.setenv(env, sha256_bytes(env.encode()))
    # A malformed sidecar would fail a report GET. The frozen tool path must never consult it.
    (case.public_root.parent / health.SIDECAR).write_bytes(b"invalid")
    def forbidden(*args, **kwargs):
        pytest.fail("a product tool executed an offline intake, cache or inference operation")
    for module, names in ((health, ("assess", "describe_rgb", "read_health")),
                          (confidence, ("compute_case_confidence", "load_region_confidence", "load_fixed_model"))):
        for name in names:
            monkeypatch.setattr(module, name, forbidden)
    token = await residency.open_case(runtime, case)
    segmented = await residency.segment(runtime, token)
    assert segmented["status"] == "ok"
    mask = segmented["result"]["mask_path"]
    values, evidence = {}, {}
    for classes in ([1], [2], [3], [2, 3]):
        params = dict(session=token, mask_path=mask, classes=classes)
        area = await runtime.handle_call("ras_area", dict(params, pixel_size_m=case.gsd_m))
        assert area["status"] == "ok"
        key = f"level_{classes[0]}_area_m2" if len(classes) == 1 else "total_damaged_area_m2"
        values[key], evidence[key] = area["result"]["area_m2"], f"@s{area['step']}.area_m2"
        if len(classes) == 1:
            vector = await runtime.handle_call("ras_vectorize", params)
            assert vector["status"] == "ok"
            key = f"level_{classes[0]}_count"
            values[key], evidence[key] = vector["result"]["count"], f"@s{vector['step']}.count"
    submitted = await runtime.handle_call("task_submit_answer", dict(session=token, answer=values, evidence=evidence))
    assert submitted["status"] == "ok" and submitted["result"]["verdict"] == "accepted"
    assert len(values) == 7 and not (case.public_root.parent / "confidence").exists()
