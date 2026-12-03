import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from starlette.applications import Starlette

from ddagent.cli import main
from ddagent.data.io import json_bytes
from ddagent.hashing import sha256_bytes, sha256_file_uncached
from ddagent.product import health
from ddagent.product.cases import CaseRegistry
from ddagent.product.upload import upload_routes

RASTERS = Path(__file__).resolve().parents[1] / "fixtures" / "rasters"
PRE, POST = RASTERS / "pre_opt.png", RASTERS / "post_opt.png"


@pytest.mark.parametrize(("gsd", "status"), [
    (-1, "red"), (0, "red"), (.04999, "red"), (.05, "yellow"), (.39999, "yellow"), (.4, "green"),
    (1.2, "green"), (1.20001, "yellow"), (2, "yellow"), (2.00001, "red")])
def test_n18_resolution_edges(gsd, status):
    assert health.resolution_status(gsd) == status


@pytest.mark.parametrize(("distance", "status"), [
    (0, "green"), (3, "green"), (3.00001, "yellow"), (5, "yellow"), (5.00001, "red")])
def test_n17_appearance_edges(distance, status):
    assert health.appearance_status(distance) == status


@pytest.mark.parametrize(("fraction", "status"), [
    (0, "green"), (.04999, "green"), (.05, "yellow"), (.2, "yellow"), (.20001, "red"), (1, "red")])
def test_n17_cloud_edges(fraction, status):
    assert health.cloud_status(fraction) == status


def test_cloud_pixel_rule_and_rgb_features():
    bands = np.array([[[200, 199, 200, 230]], [[225, 224, 226, 230]], [[204, 223, 225, 230]]],
                     dtype=np.uint8)
    observed = health.describe_rgb(bands)
    assert observed["cloud_fraction"] == .5
    assert observed["features"] == pytest.approx([*bands.mean(axis=(1, 2)), *bands.std(axis=(1, 2))])


def test_cloud_measurement_excludes_invalid_footprint_and_sharp_roofs():
    roof = np.full((3, 64, 64), 70, dtype=np.uint8)
    roof[:, 8:32, 12:44] = 225
    roof[:, 36:55, 16:48] = 225
    assert health.describe_rgb(roof)["cloud_fraction"] == 0
    yy, xx = np.ogrid[:64, :64]
    smooth = 140 + 105 * np.exp(-((xx - 32)**2 + (yy - 32)**2) / 700)
    cloudy = np.repeat(smooth.astype(np.uint8)[None], 3, axis=0)
    measured = health.describe_rgb(cloudy)
    assert measured["cloud_fraction"] > .20
    padded = np.pad(cloudy, ((0, 0), (8, 8), (12, 12)))
    with_border = health.describe_rgb(padded)
    assert with_border["cloud_fraction"] == measured["cloud_fraction"]
    assert with_border["features"] == measured["features"]
    valid = np.ones((64, 64), dtype=bool)
    valid[:, :24] = False
    cloudy[:, :, :24] = 255
    explicit = health.describe_rgb(cloudy, valid_mask=valid)
    assert explicit["features"] == health.describe_rgb(cloudy[:, :, 24:])["features"]
    assert explicit["valid_pixels"] == 64 * 40
    with pytest.raises(ValueError, match="有效像元"):
        health.describe_rgb(cloudy, np.zeros_like(valid))


def test_both_periods_removed_by_pixel_identity_before_robust_z(tmp_path, monkeypatch):
    rows = [dict(tile=tile, pixel_sha256=str(i), features=[v]*6) for i, (tile, v) in enumerate(
        [("one", 100), ("one", 200), ("two", 10), ("two", 20), ("three", 30), ("three", 40)])]
    ref = tmp_path / "reference.json"
    ref.write_bytes(json_bytes({"rows": rows}))
    monkeypatch.setattr(health, "REFERENCE", ref)
    monkeypatch.setattr(health, "REFERENCE_SHA256", sha256_file_uncached(ref))
    before = dict(features=[100]*6, pixel_sha256="0", cloud_fraction=0)
    after = dict(features=[25]*6, pixel_sha256="other", cloud_fraction=0)
    card = health.assess(before, after, .8)
    assert card["excluded_tiles"] == ["one"]
    assert card["reference_images"] == 4
    assert card["images"]["pre"]["appearance"]["value"] == pytest.approx(75 / (1.4826 * 10))
    assert card["images"]["post"]["appearance"]["value"] == 0
    assert card["status"] == "red"
    ref.write_bytes(b"{}")
    with pytest.raises(ValueError, match="参考统计校验失败"):
        health.assess(before, after, .8)


def test_cli_rejects_red_with_complete_card_and_empty_registry(tmp_path, capsys):
    target = tmp_path / "registry"
    rc = main(["case", "create", "--registry", str(target), "--weights-root", str(tmp_path / "seed"),
               "--pre", str(PRE), "--post", str(POST), "--name", "合成", "--gsd", "10"])
    err = capsys.readouterr().err
    assert rc == 1
    assert all(term in err for term in ("红灯", "拒绝登记", "灾前", "灾后", "10 米/像元", "稳健 z", "粗略指标", "雷达"))
    assert list(target.iterdir()) == []


@pytest.mark.anyio
async def test_web_red_rejection_and_yellow_intake_with_original_identity(tmp_path):
    from ddagent.data.roots import build_public_root

    source = tmp_path / "source"
    (source / "checkpoints").mkdir(parents=True)
    (source / "images").mkdir()
    (source / "checkpoints/seg_building_damage.safetensors").write_bytes(b"synthetic optical checkpoint")
    weights = tmp_path / "seed"
    build_public_root(source, weights)
    registry = CaseRegistry(tmp_path / "registry", weights)
    token = b"a" * 32
    app = Starlette(routes=upload_routes(registry, token))
    origin = "http://127.0.0.1:8000"
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 2345))
    fields = {"name": "合成<案例>", "source": "测试", "aligned": "yes", "modality": "optical", "gsd": "10"}
    files = {"pre": (PRE.name, PRE.read_bytes()), "post": (POST.name, POST.read_bytes())}
    async with httpx.AsyncClient(transport=transport, base_url=origin,
                                 headers={"authorization": "Bearer " + token.decode()}) as http:
        page = await http.get("/cases/new")
        assert page.status_code == 200 and page.headers["Referrer-Policy"] == "strict-origin"
        assert (await http.post("/cases", headers={"origin": "null"})).status_code == 403
        red = await http.post("/cases", data=fields, files=files, headers={"accept": "text/html"})
        assert red.status_code == 422
        assert all(term in red.text for term in ("合成&lt;案例&gt; · 红灯拒绝登记", "10 米/像元", "疑似云雾", "雷达"))
        assert registry.ids() == []
        fields.update(gsd="0.8", pre_date="2026-01-02", post_date="2026-01-01")
        reversed_dates = await http.post("/cases", data=fields, files=files)
        assert reversed_dates.status_code == 422
        assert any("灾后日期早于灾前日期" in reason for reason in reversed_dates.json()["health"]["reasons"])
        dated_page = await http.post("/cases", data=fields, files=files, headers={"accept": "text/html"})
        assert dated_page.status_code == 422 and "灾后日期早于灾前日期" in dated_page.text
        assert registry.ids() == []
        fields["post_date"] = "2026-01-02"
        yellow = await http.post("/cases", data=fields, files=files, headers={"accept": "text/html"})
    assert yellow.status_code == 201 and "黄灯" in yellow.text and "优先人工复核" in yellow.text
    case = registry.open(registry.ids()[0])
    path = case.public_root.parent / "case.json"
    original = path.read_bytes()
    card = health.read_health(case)
    assert card["dates"] == {"pre": "2026-01-02", "post": "2026-01-02"} and card["status"] == "yellow"
    assert card["case_id"] == case.case_id and card["manifest_sha256"] == case.manifest_sha256
    assert "health" not in json.loads(original)
    (path.parent / health.SIDECAR).unlink()
    assert health.read_health(case) is None
    restored = health.backfill_health(case)
    assert restored == card
    assert sha256_bytes(path.read_bytes()) == sha256_bytes(original)
    assert health.backfill_health(case) == restored


def test_geotiff_cli_auto_gsd_receipt_hash_and_reopen(tmp_path, capsys):
    from ddagent.data.roots import build_public_root

    source = tmp_path / "source"
    (source / "checkpoints").mkdir(parents=True)
    (source / "images").mkdir()
    (source / "checkpoints/seg_building_damage.safetensors").write_bytes(b"synthetic optical checkpoint")
    weights, target = tmp_path / "seed", tmp_path / "cases"
    build_public_root(source, weights)
    pre, post = RASTERS / "pre_opt.tif", RASTERS / "post_opt.tif"
    code = main(["case", "create", "--pre", str(pre), "--post", str(post), "--registry", str(target),
                 "--weights-root", str(weights), "--name", "现场\n复核", "--source", "内部\x00示例"])
    out = capsys.readouterr()
    assert code == 0, out.err
    case_id = json.loads(out.out)["case_id"]
    registry = CaseRegistry(target)
    case = registry.open(case_id)
    assert case.gsd_m == pytest.approx(.80) and case.name.isprintable() and case.source.isprintable()
    record = health.read_preprocess(case)
    assert record["source_gsd_m"] == pytest.approx(.30)
    assert record["gsd_source"] == "geotiff" and record["resampled"]
    assert record["inputs"]["pre"]["sha256"] == sha256_file_uncached(pre)
    assert record["inputs"]["post"]["sha256"] == sha256_file_uncached(post)
    assert record["manifest_sha256"] == case.manifest_sha256
    assert health.read_health(case)["registration"]["status"] == "green"
    receipt = case.public_root.parent / health.PREPROCESS_SIDECAR
    receipt.write_bytes(receipt.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="SHA-256"):
        registry.open(case_id)


def test_health_sidecar_rejects_another_case(tmp_path):
    record = {"case_id": "other", "manifest_sha256": "m", "reference_sha256": health.REFERENCE_SHA256}
    (tmp_path / health.SIDECAR).write_bytes(json_bytes(record))
    case = SimpleNamespace(public_root=tmp_path / "public", case_id="this", manifest_sha256="m")
    with pytest.raises(ValueError, match="不一致"):
        health.read_health(case)
