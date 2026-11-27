"""Opt-in N08 regression against two registered xBD development cases and native loopback gateways.

The operator supplies an isolated run root and a development-only plan via
DDA_N08_REGRESSION_PLAN. Inputs, checkpoint, benchmark manifest and numeric
expectations are verified from their original bytes or native tool results.
"""

import json
import os
from pathlib import Path

import httpx
import pytest

from ddagent.agent.mcp_client import AdminClient, GatewayMCP
from ddagent.data.io import read_json
from ddagent.hashing import sha256_file_uncached
from ddagent.ledger import store as disk
from ddagent.product.cases import CaseRegistry
from ddagent.product.conversation import local_report_url, loopback_origin, read_result
from ddagent.product.fields import REPORT_FIELDS

pytestmark = [pytest.mark.realdata, pytest.mark.gpu]


@pytest.fixture(scope="module")
def plan():
    path = os.environ.get("DDA_N08_REGRESSION_PLAN")
    if not path:
        pytest.skip("requires two registered xBD development cases and native loopback gateways")
    data = read_json(Path(path))
    assert len(data["cases"]) == 2
    for key in ("origin", "benchmark_origin"):
        assert data[key] == loopback_origin(data[key])
    for case in data["cases"]:
        manifest = Path(data["dev_manifests"]) / (case["benchmark_id"] + ".json")
        assert manifest.parent.name == "dev" and sha256_file_uncached(manifest) == case["manifest_sha256"]
        assert read_json(manifest)["split"] == "dev"
    return data


def registered(plan, case):
    item = CaseRegistry(Path(plan["registry"])).open(case["case_id"])
    assert item.demo_xbd and item.weight_sha256 == plan["weight_sha256"]
    for role, path in (("pre_image", item.pre_rel), ("post_image", item.post_rel)):
        assert sha256_file_uncached(item.public_root / "images" / path) == case["inputs"][role]
    return item


def mcp(origin):
    return GatewayMCP(origin + "/mcp", os.environ["DDA_AGENT_TOKEN"])


async def observation(client, name, **args):
    row, _ = await client.call(name, args)
    return row


async def open_case(client, identifier):
    row = await observation(client, "task_open", task_id=identifier)
    assert row["status"] == "ok"
    return row["result"]


def directory(plan, case, state):
    assert state.task_id == case["case_id"] + "_task0"
    return disk.child(Path(plan["runtime"]), case["case_id"], "runs", state.run_id, state.task_id, state.attempt_id)


@pytest.mark.anyio
async def test_dev_case_and_benchmark_open_only_their_own_identifiers(plan):
    first, second = plan["cases"]
    async with mcp(plan["origin"]) as product, mcp(plan["benchmark_origin"]) as benchmark:
        await product.list_tools()
        await benchmark.list_tools()
        for case in (first, second):
            registered(plan, case)
            assert (await observation(product, "task_open", task_id=case["benchmark_id"]))["error"]["code"] == "E-05"
            for identifier in (case["case_id"], case["case_id"] + "_task0"):
                assert (await observation(benchmark, "task_open", task_id=identifier))["error"]["code"] == "E-05"
        b = await open_case(benchmark, first["benchmark_id"])
        p = await open_case(product, first["case_id"])
        assert "level_1_count" in p["answer_fields_hint"] and "level_1_count" not in b["answer_fields_hint"]
        for client, other in ((product, b), (benchmark, p)):
            row = await observation(client, "meta_inspect_scene", session=other["session"])
            assert row["error"]["code"] == "E-05"
        other = await open_case(product, second["case_id"])
        other_input = registered(plan, first).public_root / "images" / "pre.png"
        denied = await observation(product, "seg_building_damage", session=other["session"],
                                   pre_image_path=str(other_input), post_image_path="@in.post_image.image_path")
        assert denied["status"] == "rejected"
        invalid = await observation(product, "task_submit_answer", session=p["session"], answer={"area": 0}, evidence={})
        assert invalid["error"]["code"] == "E-01"
        for origin, session in ((plan["origin"], p), (plan["origin"], other), (plan["benchmark_origin"], b)):
            async with AdminClient(origin, os.environ["DDA_ADMIN_TOKEN"]) as admin:
                await admin.close(session["session"], "aborted")


def test_upload_guards_with_original_files(plan, monkeypatch):
    item = registered(plan, plan["cases"][0])
    pre = item.public_root / "images" / item.pre_rel
    post = item.public_root / "images" / item.post_rel
    reg = CaseRegistry(Path(plan["registry"]), Path(plan["seed"]))
    prior = sorted(reg.ids())
    # Supply real files under invalid form names. The oversize input is the
    # unmodified optical checkpoint and is rejected before image decoding.
    weight = Path(plan["seed"]) / "checkpoints/seg_building_damage.safetensors"
    cases = [(pre, "../" + pre.name, "文件名"), (pre, "pre.tif", "签名"),
             (Path(plan["license"]), "pre.png", "编码"), (weight, "pre.png", "32 MiB")]
    for path, filename, reason in cases:
        with path.open("rb") as before, post.open("rb") as after, pytest.raises(ValueError, match=reason):
            reg.create_files(before, filename, after, post.name, gsd=item.gsd_m, name=item.name)
    with monkeypatch.context() as patch:
        patch.setattr("ddagent.product.cases.secrets.token_hex", lambda n: item.case_id.removeprefix("case-"))
        with pytest.raises(FileExistsError):
            reg.create(pre, post, gsd=item.gsd_m, name=item.name)
    assert sorted(reg.ids()) == prior
    with httpx.Client(base_url=plan["origin"], trust_env=False, timeout=90) as http:
        assert http.get("/cases/new").status_code == 200
        assert http.get("/cases/new", headers={"Forwarded": "for=external"}).status_code == 403
        assert http.post("/cases").status_code == 403
        with pre.open("rb") as before, post.open("rb") as after:
            upload = http.post("/cases", files={"pre": (pre.name, before), "post": (post.name, after)},
                headers={"Authorization": "Bearer " + os.environ["DDA_ADMIN_TOKEN"]},
                data={"name": item.name, "source": item.source, "gsd": str(item.gsd_m),
                      "modality": "optical", "aligned": "yes"})
        assert upload.status_code == 201
        uploaded = reg.open(upload.json()["case_id"])
        assert uploaded.manifest_sha256 == item.manifest_sha256


@pytest.mark.anyio
@pytest.mark.parametrize("index", [0, 1], ids=["first-dev-case", "second-dev-case"])
async def test_native_report_matches_per_class_tool_receipts(plan, index):
    case = plan["cases"][index]
    item = registered(plan, case)
    origin = plan["origin"]
    async with mcp(origin) as client, AdminClient(origin, os.environ["DDA_ADMIN_TOKEN"]) as admin:
        await client.list_tools()
        token = (await open_case(client, case["case_id"]))["session"]
        state = await admin.confirmed_session(token)
        attempt = directory(plan, case, state)
        assert state.group == "DEMO" and state.profile == "base"
        result = await observation(client, "seg_building_damage", session=token, pre_image_path="@in.pre_image.image_path",
                                   post_image_path="@in.post_image.image_path")
        assert result["status"] == "ok", result.get("error", {}).get("code")
        mask = result["result"]["mask_path"]
        expected, refs = {}, {}
        for levels in ([1], [2], [3], [2, 3]):
            args = {"session": token, "mask_path": mask, "classes": levels}
            area = await observation(client, "ras_area", **args, pixel_size_m=item.gsd_m)
            key = "total_damaged_area_m2" if len(levels) == 2 else f"level_{levels[0]}_area_m2"
            assert area["status"] == "ok"
            expected[key], refs[key] = area["result"]["area_m2"], f"@s{area['step']}.area_m2"
            if len(levels) == 1:
                count = await observation(client, "ras_vectorize", **args)
                assert count["status"] == "ok"
                key = f"level_{levels[0]}_count"
                expected[key], refs[key] = count["result"]["count"], f"@s{count['step']}.count"
        submitted = await observation(client, "task_submit_answer", session=token, answer=expected, evidence=refs)
        assert submitted["status"] == "ok"
        url = local_report_url(origin, submitted["result"]["evidence_url"], token)
        await admin.close(token, "done")
        status, response = await read_result(url, case["case_id"])
        assert status == "submitted" and response["complete_report"]
        assert {k: row["value"] for k, row in response["measurements"].items()} == expected
        calls = [json.loads(line) for line in (attempt / "calls.jsonl").read_bytes().splitlines()]
        seg = next(c for c in calls if c["tool"] == "seg.building_damage")
        native = seg["raw_output"]["_meta"]
        assert seg["executed"] and not seg["metrics"]["cache_hit"]
        assert native["gpu_slot"] == 0 and native["forward_ms"] > 0 and native["pid"] > 0
        disk.write_json(Path(plan["evidence"]) / (case["slug"] + ".json"),
            {"case_id": case["case_id"], "run_id": state.run_id, "inputs": case["inputs"],
             "measurements": response["measurements"], "dora_forward_ms": native["forward_ms"]})


@pytest.mark.anyio
async def test_failed_native_output_publication_is_incomplete(plan):
    case = plan["cases"][-1]
    async with mcp(plan["origin"]) as client, AdminClient(plan["origin"], os.environ["DDA_ADMIN_TOKEN"]) as admin:
        await client.list_tools()
        token = (await open_case(client, case["case_id"]))["session"]
        state = await admin.confirmed_session(token)
        attempt = directory(plan, case, state)
        # Reserve the next output directory in this disposable regression run.
        # The native model runs; publishing its actual output must fail at Q5.
        (attempt / "artifacts" / f"c-{state.next_step:04d}").mkdir(parents=True)
        row = await observation(client, "seg_building_damage", session=token,
                                pre_image_path="@in.pre_image.image_path", post_image_path="@in.post_image.image_path")
        assert row["status"] == "failed" and "未完成" in row["error"]["message"]
        assert not list((attempt / "artifacts").rglob("*.*"))
        for leaf in ("artifacts.json", "ledger.json"):
            if (attempt / leaf).is_file():
                assert read_json(attempt / leaf) == []
        last = json.loads((attempt / "calls.jsonl").read_bytes().splitlines()[-1])
        assert last["guard_events"][-1]["check"] == "Q5" and last["executed"]
        submitted = await observation(client, "task_submit_answer", session=token,
                                      answer=dict.fromkeys(REPORT_FIELDS), evidence={})
        assert submitted["status"] == "ok"
        url = local_report_url(plan["origin"], submitted["result"]["evidence_url"], token)
        status, result = await read_result(url, case["case_id"])
        assert status == "incomplete" and "未完成" in result["reply"]
        await admin.close(token, "done")


@pytest.mark.anyio
async def test_persisted_model_refusal_reaches_dialogue_and_report(plan):
    """Replay an actual development-case submission without another provider request."""
    source = plan.get("accepted_refusal")
    if not source:
        pytest.skip("requires a recorded model refusal from the same development images")
    attempt = Path(source["attempt"])
    for name in ("submits.jsonl", "case_question.json", "evidence/receipt.json"):
        assert sha256_file_uncached(attempt / name) == source["files"][name]
    actual = read_json(attempt / "evidence/receipt.json")
    case, = [item for item in plan["cases"] if item["inputs"] == actual["inputs"]]
    registered(plan, case)
    submission = json.loads((attempt / "submits.jsonl").read_bytes().splitlines()[-1])
    answer = submission["answer"]
    assert submission["submitted_by"] == "agent" and submission["verdict"] == "accepted"
    assert REPORT_FIELDS.keys() <= answer.keys() and all(answer[k] is None for k in REPORT_FIELDS)
    text = answer["model_summary"]
    assert actual["summary"] == text and text.startswith("不支持") and actual["write_failed"] is False
    origin = plan["origin"]
    async with mcp(origin) as client, AdminClient(origin, os.environ["DDA_ADMIN_TOKEN"]) as admin:
        await client.list_tools()
        token = (await open_case(client, case["case_id"]))["session"]
        try:
            question = read_json(attempt / "case_question.json")
            assert (await admin.http.post(f"/admin/sessions/{token}/case-question", json=question)).is_success
            row = await observation(client, "task_submit_answer", session=token, answer=answer,
                                    evidence=submission["evidence"])
            assert row["status"] == "ok" and row["result"]["verdict"] == "accepted"
            url = local_report_url(origin, row["result"]["evidence_url"], token)
            status, result = await read_result(url, case["case_id"])
            assert status == "unsupported" and result["reply"] == text
            async with httpx.AsyncClient(trust_env=False) as http:
                page = await http.get(url)
                assert page.status_code == 200 and "<b>不支持</b>" in page.text
                assert "<b>未完成</b>" not in page.text and "<h3>模型生成</h3>" in page.text
        finally:
            await admin.close(token, "done")
