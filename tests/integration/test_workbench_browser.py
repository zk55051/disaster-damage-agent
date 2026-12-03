"""Exercise the browser boundary, private conversation scope and report/review hand-off."""

from types import SimpleNamespace

import httpx
import pytest
from starlette.applications import Starlette

from ddagent.config import load_gateway
from ddagent.data.roots import build_public_root
from ddagent.product.cases import CaseRegistry
from ddagent.product.report_http import report_routes
from ddagent.product.workbench import COOKIE, Workbench
from tests.integration.test_regional_review import BASE, ORIGIN, form, synthetic

pytestmark = pytest.mark.anyio
ORIGIN_HEADER = {"Origin": ORIGIN}
ADMIN = "u" * 40
TICKET = "z" * 42


def application(tmp_path, monkeypatch):
    config = load_gateway(BASE / "configs/gateway.product.example.yaml")
    for env, value in ((config.auth.agent_token_env, "a" * 40), (config.auth.admin_token_env, ADMIN),
                       (config.auth.signing_secret_env, "s" * 40), ("DDA_WORKBENCH_TICKET", TICKET)):
        monkeypatch.setenv(env, value)
    source = tmp_path / "resources"
    (source / "images").mkdir(parents=True)
    (source / "checkpoints").mkdir()
    (source / "checkpoints/seg_building_damage.safetensors").write_bytes(b"synthetic checkpoint")
    weights = tmp_path / "weights"
    build_public_root(source, weights)
    registry = CaseRegistry(tmp_path / "cases", weights)
    runtime = SimpleNamespace(registry=registry, executors={}, find_store=lambda token: None)
    bench = Workbench(runtime, config, ADMIN.encode())
    app = Starlette(routes=[*bench.routes(), *report_routes(config, lambda token: runtime.find_store(token))])
    app.state.workbench = bench
    return app, runtime, config


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 99)), base_url=ORIGIN)


async def launch(http):
    return await http.post("/workbench/session", json={"ticket": TICKET}, headers=ORIGIN_HEADER)


async def test_optional_wgs84_buildings_bound_at_upload(tmp_path, monkeypatch):
    from ddagent.product.health import read_preprocess
    from ddagent.product.spatial import OUTLINES
    from tests.unit.test_n18_spatial import collection, feature

    app, runtime, _ = application(tmp_path, monkeypatch)
    rasters = BASE / "tests/fixtures/rasters"
    files = {"pre": ("before.tif", (rasters / "pre_opt.tif").read_bytes()),
             "post": ("after.tif", (rasters / "post_opt.tif").read_bytes())}
    async with client(app) as http:
        assert (await launch(http)).status_code == 200
        url = "/workbench/upload"
        files["footprints"] = ("footprints.geojson", b"[]")
        assert (await http.post(url, files=files, headers=ORIGIN_HEADER)).status_code == 400
        assert not runtime.registry.ids()
        files["footprints"] = ("footprints.geojson", collection(feature(1, 1)).getvalue())
        res = await http.post(url, files=files, headers=ORIGIN_HEADER)
        assert res.status_code == 201
        case = runtime.registry.open(res.json()["case_id"])
        assert read_preprocess(case)["building_footprints"]["count"] == 1
        assert (case.public_root.parent / OUTLINES).is_file() and not (case.public_root / OUTLINES).exists()


async def test_ticket_pair_origin_and_geotiff_upload(tmp_path, monkeypatch):
    app, runtime, _ = application(tmp_path, monkeypatch)
    async with client(app) as one, client(app) as two:
        landing = await one.get("/workbench")
        assert landing.status_code == 200 and TICKET not in landing.text
        assert (await one.get("/workbench/cases")).status_code == 403
        assert (await one.post("/workbench/session", json={"ticket": TICKET})).status_code == 403
        assert (await one.post("/workbench/session", json={"ticket": TICKET}, headers={"Origin": "null"})).status_code == 403
        opened = await launch(one)
        assert opened.status_code == 200 and TICKET not in opened.text
        assert "HttpOnly" in opened.headers["set-cookie"] and "SameSite=strict" in opened.headers["set-cookie"]
        assert (await launch(two)).status_code == 403
        assert (await one.get("/workbench/cases", headers={"X-Forwarded-For": "127.0.0.1"})).status_code == 403
        assert (await one.get("/workbench/cases", headers={"Host": "elsewhere.test"})).status_code == 403

        rasters = BASE / "tests/fixtures/rasters"
        files = {"pre": ("before.tif", (rasters / "pre_opt.tif").read_bytes()),
                 "post": ("after.tif", (rasters / "post_opt.tif").read_bytes())}
        red = await one.post("/workbench/upload", files=files, data={"gsd": "10"}, headers=ORIGIN_HEADER)
        assert red.status_code == 422 and red.json()["health"]["status"] == "red" and not runtime.registry.ids()
        assert (await one.get("/workbench/progress")).json()["phase"] == "blocked"
        assert (await one.post("/workbench/upload", files=files)).status_code == 403
        created = await one.post("/workbench/upload", files=files, data={"name": "测试"}, headers=ORIGIN_HEADER)
        assert created.status_code == 201 and created.json()["preprocess"]["gsd_source"] == "geotiff"
        assert created.json()["preprocess"]["working_gsd_m"] == pytest.approx(.8)
        assert (await one.get("/workbench/progress")).json()["phase"] == "registered"
        pair = (await two.post("/workbench/pair", json={}, headers=ORIGIN_HEADER)).json()
        path = "/workbench/pair/" + pair["pair"]
        assert (await two.get("/workbench/cases")).status_code == 403
        assert (await two.post(path)).status_code == 403
        assert (await two.post(path, headers={"Authorization": "Bearer " + ADMIN})).status_code == 200
        assert (await two.post(path, headers={"Authorization": "Bearer " + ADMIN})).status_code == 404
        listed = (await two.get("/workbench/cases")).json()["cases"]
        assert [c["case_id"] for c in listed] == [created.json()["case_id"]]
        assert two.cookies[COOKIE] != one.cookies[COOKIE]


async def test_chat_report_stays_with_browser_and_case(tmp_path, monkeypatch):
    from ddagent.product import workbench_agent

    app, runtime, config = application(tmp_path, monkeypatch)
    first, second = "1" * 32, "2" * 32
    stores = {t: synthetic(tmp_path / t, t, config, with_case=True) for t in (first, second)}
    runtime.find_store = stores.get
    monkeypatch.setattr(runtime.registry, "ids", lambda: [s.case.case_id for s in stores.values()])
    observed = []

    async def answer(_, __, case_id, question, history):
        observed.append((case_id, history))
        return {"answer": "测试结果", "status": "ok", "session": None if history else case_id[5:]}

    monkeypatch.setattr(workbench_agent, "answer_case", answer)
    async with client(app) as http, client(app) as other:
        assert (await launch(http)).status_code == 200
        case = stores[first].case.case_id
        payload = {"case_id": case, "question": "请出报告"}
        full = (await http.post("/workbench/chat", json=payload, headers=ORIGIN_HEADER)).json()
        report, review = full["report_url"], full["review_url"]
        assert report.startswith("/reports/") and review and len(full["history"]) == 2
        assert all("session" not in line and first not in line["content"] for line in full["history"])
        content = await http.get(report)
        assert content.status_code == 200 and "frame-ancestors 'self'" in content.headers["content-security-policy"]
        paired = await http.get(review)
        assert paired.status_code == 200 and "ddagent_region_pair=" in paired.headers["set-cookie"]
        assert "frame-ancestors 'self'" in paired.headers["content-security-policy"] and "授权本机浏览器" not in paired.text
        fields = {**form(paired.text), "decision": "confirm", "note": "", "reviewer": ""}
        assert (await http.post(review, data=fields)).status_code == 403
        assert (await http.post(review, data=fields, headers=ORIGIN_HEADER)).status_code == 303
        second_answer = (await http.post("/workbench/chat", json={**payload, "question": "继续复核什么？"},
                                         headers=ORIGIN_HEADER)).json()
        assert second_answer["report_url"].split("?")[0] == report.split("?")[0]
        assert len(second_answer["history"]) == 4 and observed[-1][1][-1]["session"] == first

        assert (await http.get("/workbench/cases/" + stores[second].case.case_id + "/history")).json()["history"] == []
        pair = (await other.post("/workbench/pair", json={}, headers=ORIGIN_HEADER)).json()["pair"]
        await other.post("/workbench/pair/" + pair, headers={"Authorization": "Bearer " + ADMIN})
        assert (await other.get("/workbench/cases/" + case + "/history")).json()["history"] == []
        assert "frame-ancestors 'none'" in (await other.get(report)).headers["content-security-policy"]
        assert "授权本机浏览器" in (await other.get(review)).text
        assert (await other.post(review, data=fields, headers=ORIGIN_HEADER)).status_code == 403


async def test_model_error_replies_are_safe_and_history_stays_empty(tmp_path, monkeypatch):
    from ddagent.agent.llm import LLMError
    from ddagent.product import workbench_agent
    from ddagent.product.workbench import WorkbenchSetupRequired

    app, runtime, _ = application(tmp_path, monkeypatch)
    case_id = "case-" + "e" * 32
    monkeypatch.setattr(runtime.registry, "ids", lambda: [case_id])
    errors = iter([WorkbenchSetupRequired("private diagnostic"), LLMError("n18_budget_limit"),
                   ValueError("private diagnostic")])

    async def fail(*args):
        raise next(errors)

    monkeypatch.setattr(workbench_agent, "answer_case", fail)
    async with client(app) as http:
        await launch(http)
        for status, expected in [(503, "星号框"), (429, "预算"), (400, "证据无效")]:
            reply = await http.post("/workbench/chat", json={"case_id": case_id, "question": "研判"},
                                    headers=ORIGIN_HEADER)
            assert reply.status_code == status and expected in reply.json()["error"]
            assert "private diagnostic" not in reply.text
        assert (await http.get("/workbench/cases/" + case_id + "/history")).json()["history"] == []
