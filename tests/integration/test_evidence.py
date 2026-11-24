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
            with Image.open(io.BytesIO(image.content)) as png:
                assert png.size == (64, 64) and png.getextrema() != ((0, 0),) * 3
            assert (await client.get(image_url.replace("sig=", "sig=0"))).status_code == 403
        links = re.findall(r'<a href="([^"]+)"', page.text)
        assert links
        for link in links:
            assert (await client.get(html.unescape(link))).status_code == 200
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
