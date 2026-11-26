"""Real signed HTTP requests, offline rendering and private-path isolation."""

import html
import io
import json
import re
import time
from pathlib import Path

import httpx
import pytest
from PIL import Image
from starlette.applications import Starlette

from ddagent.gateway.evidence import NOTICE, public_tree, routes, signed_url

pytestmark = pytest.mark.anyio


async def test_signed_page_and_real_image_download(answer_gateway):
    c = answer_gateway
    s = await c.create()
    # Question and numeric-ignored free text remain untrusted Jinja text.
    c.store.task(s).question = "<script>alert('synthetic')</script> Historical image?"
    value, ref = await c.chain(s)
    vector = await c.call(s, "ras_vectorize", mask_path="@s0.mask_path", classes=[3])
    assert vector["status"] == "ok", vector
    result = await c.call(s, "task_submit_answer", answer={"area": value, "note": "<img onerror=alert(1)>"},
                          evidence={"area": ref})
    assert result["status"] == "ok", result
    url = result["result"]["evidence_url"]
    app = Starlette(routes=routes(c.store))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:0") as client:
        page = await client.get(url)
        assert page.status_code == 200 and NOTICE in page.text and "Built with DINOv3" in page.text
        assert "© OpenStreetMap contributors" in page.text
        assert "<script>" not in page.text and "&lt;script&gt;" in page.text and "onerror=alert" in page.text
        images = re.findall(r'<img src="([^"]+)"', page.text)
        assert len(images) == 3 and all(image.startswith("/artifacts/") for image in images)
        assert "灾前与灾后影像" in page.text and "声明值不表示经过独立测量" in page.text
        for image_url in images:
            image_url = html.unescape(image_url)
            image = await client.get(image_url)
            assert image.status_code == 200 and image.headers["content-type"] == "image/png"
            name = assert_download_name(image, "inline")
            assert name in {f"{s.task_id}_scene_pre_image.png", f"{s.task_id}_scene_post_image.png",
                            f"{s.task_id}_s0_mask_path_overlay.png"}
            with Image.open(io.BytesIO(image.content)) as png:
                assert png.size == (64, 64) and png.getextrema() != ((0, 0),) * 3
            assert (await client.get(image_url.replace("sig=", "sig=0"))).status_code == 403
        links = re.findall(r'<a href="([^"]+)" download>', page.text)
        assert len(links) == 2 and len(re.findall(r'<a href=', page.text)) == 2
        for link, name, media in zip(links, (f"{s.task_id}_s0_mask_path.tif", f"{s.task_id}_s2_vector_path.geojson"),
                                     ("application/octet-stream", "application/geo+json"), strict=True):
            downloaded = await client.get(html.unescape(link))
            assert downloaded.status_code == 200 and downloaded.headers["content-type"] == media
            assert assert_download_name(downloaded, "attachment") == name
            if media == "application/geo+json":
                assert downloaded.json()["type"] == "FeatureCollection"
        assert (await client.get(url.replace("sig=", "sig=0"))).status_code == 403
        expired = signed_url(c.config, f"/evidence/{s.session}", int(time.time()) - 1)
        assert (await client.get(expired)).status_code == 403
        for query in ("exp=abc&sig=abc", "exp=-1&sig=abc", "exp=1&exp=2&sig=abc"):
            assert (await client.get(f"/evidence/{s.session}?{query}")).status_code == 403
        other = await c.create(task=1)
        assert (await client.get(url.replace(s.session, other.session))).status_code == 403
        # Correctly signed unknown or unregistered handles still cannot be served.
        missing = signed_url(c.config, f"/artifacts/{other.session}/@s0.mask_path", int(time.time()) + 60)
        assert (await client.get(missing)).status_code == 404
        mask = c.store.artifacts[s.session]["@s0.mask_path"]
        original = Path(mask.path).read_bytes()
        Path(mask.path).write_bytes(b"tampered")
        assert (await client.get(html.unescape(links[0]))).status_code == 404
        Path(mask.path).write_bytes(original)
        # Display derivatives are receipt-bound too, including both scene images.
        downloads = json.loads((c.store.directory(s) / "evidence/downloads.json").read_text(encoding="utf-8"))
        for image_url in images:
            handle = html.unescape(image_url).split("?")[0].rsplit("/", 1)[1]
            path = c.store.directory(s) / "evidence" / downloads[handle]["filename"]
            original = path.read_bytes()
            path.write_bytes(b"tampered preview")
            assert (await client.get(html.unescape(image_url))).status_code == 404
            path.write_bytes(original)
    bundle = json.loads((c.store.directory(s) / "evidence/bundle.json").read_text(encoding="utf-8"))
    assert bundle["overlays"][0]["url"].startswith("/artifacts/")
    assert [scene["role"] for scene in bundle["scenes"]] == ["pre_image", "post_image"]
    text = json.dumps(bundle)
    assert str(c.paths.runs_root) not in text and str(c.paths.data_public) not in text and "c" * 48 not in text
    assert public_tree({"untrusted": "/artifacts/anything?exp=123&sig=abc"}, c.store, s)["untrusted"] == "[redacted path]"


def assert_download_name(response, disposition):
    header = response.headers["content-disposition"]
    match = re.fullmatch(rf'{disposition}; filename="([A-Za-z0-9_-]+\.[a-z]+)"; filename\*=UTF-8\'\'(.+)', header)
    assert match and match[1] == match[2]
    assert all(value not in match[1] for value in ("@", "..", "/", "\\", "\r", "\n", "\x00"))
    return match[1]


async def test_registered_png_download_stays_inline(answer_gateway):
    c = answer_gateway
    s = await c.create()
    next(r for r in c.store.inputs[s.session] if r.role == "post_image").declared.modality = "sar"
    seg = await c.call(s, "seg_building_damage_opt_sar", pre_image_path="@in.pre_image.image_path",
                       post_image_path="@in.post_image.image_path")
    assert seg["status"] == "ok", seg
    area = await c.call(s, "ras_area", mask_path=seg["result"]["mask_path"], classes=[3], pixel_size_m=.3)
    result = await c.call(s, "task_submit_answer", answer={"area": area["result"]["area_m2"]},
                          evidence={"area": f"@s{area['step']}.area_m2"})
    assert result["result"]["verdict"] == "accepted"
    app = Starlette(routes=routes(c.store))
    url = signed_url(c.config, f"/artifacts/{s.session}/{seg['result']['mask_path']}", int(time.time()) + 60)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:0") as client:
        image = await client.get(url)
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert assert_download_name(image, "inline") == f"{s.task_id}_s0_mask_path.png"
    with Image.open(io.BytesIO(image.content)) as png:
        assert png.size == (64, 64)


async def test_div_literal_evidence_generates_upstream_overlay(answer_gateway):
    c = answer_gateway
    s = await c.create()
    value, _ = await c.chain(s)
    div = await c.call(s, "calc_div", a=value, b=value)
    result = await c.call(s, "task_submit_answer", answer={"area": div["result"]["ratio"]},
                          evidence={"area": f"@s{div['step']}.ratio"})
    assert result["result"]["verdict"] == "accepted"
    bundle = json.loads((c.store.directory(s) / "evidence/bundle.json").read_text(encoding="utf-8"))
    assert [o["handle"] for o in bundle["overlays"]] == ["@s0.mask_path"]


async def test_requested_scale_and_rejected_submission_survive_acceptance(answer_gateway):
    c = answer_gateway
    s = await c.create()
    seg = await c.call(s, "seg_building_damage", pre_image_path="@in.pre_image.image_path",
                       post_image_path="@in.post_image.image_path")
    area = await c.call(s, "ras_area", mask_path=seg["result"]["mask_path"], classes=[3], pixel_size_m=.7)
    answer = {"area": area["result"]["area_m2"]}
    first = await c.call(s, "task_submit_answer", answer=answer, evidence={})
    assert first["result"]["verdict"] == "rejected"
    ref = f"@s{area['step']}.area_m2"
    final = await c.call(s, "task_submit_answer", answer=answer, evidence={"area": ref})
    assert final["result"]["verdict"] == "accepted"
    directory = c.store.directory(s) / "evidence"
    bundle = json.loads((directory / "bundle.json").read_text(encoding="utf-8"))
    assert [(r["seq"], r["verdict"]) for r in bundle["submissions"]] == [(0, "rejected"), (1, "accepted")]
    assert all("evidence_url" not in r for r in bundle["submissions"])
    assert bundle["calls"][1]["requested_args"]["pixel_size_m"] == .7
    assert bundle["calls"][1]["resolved_args"]["pixel_size_m"] == .3
    assert bundle["measurements"] == [{"field": "area", "value": answer["area"], "ref": ref,
                                       "step": area["step"], "tool": "ras.area", "receipt_value": answer["area"]}]
    page = (directory / "index.html").read_text(encoding="utf-8")
    assert "请求 0.7 m，绑定 0.3 m" in page and "缺少本次工具回执引用" in page
    assert page.index("第 1 次提交已拒收") < page.index("第 2 次提交已接收")
    assert "gateway.task_submit_answer · 提交已拒收" in page


async def test_unverified_submission_does_not_gain_a_numeric_receipt(answer_gateway):
    c = answer_gateway
    s = await c.create()
    attempts = s.answer_retries_left + 1
    for _ in range(attempts):
        result = await c.call(s, "task_submit_answer", answer={"area": 14}, evidence={})
    assert result["result"]["verdict"] == "accepted_unverified"
    directory = c.store.directory(s) / "evidence"
    bundle = json.loads((directory / "bundle.json").read_text(encoding="utf-8"))
    assert len(bundle["submissions"]) == attempts and not bundle["overlays"]
    assert bundle["measurements"][0]["receipt_value"] is None
    page = (directory / "index.html").read_text(encoding="utf-8")
    assert "提交已接收，证据待核实" in page and "缺少可复核的数值引用" in page
    assert "量测回执 · 步骤" not in page and "像元尺寸已校正" not in page
