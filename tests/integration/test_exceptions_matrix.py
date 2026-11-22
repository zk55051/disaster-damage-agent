"""E01–E17 through real SDK Streamable HTTP, paired with durable audit.

Information events never become errors. E09 uses the frozen REPLAYED record
representation (01 §5.2, 02 §5.3, 03 §7), with byte-identical original output.
"""

import json

import pytest

from ddagent.hashing import canonical_json
from ddagent.schemas.submit import SubmitRecord

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}
pytestmark = [pytest.mark.anyio,
              pytest.mark.parametrize("gateway_process", [{"isolation_server": True}], indirect=True)]


def error(obs, record, code, *, status="rejected", retryable=True, source="model"):
    assert obs["status"] == status
    assert {key: obs["error"][key] for key in ("code", "retryable", "source")} == {
        "code": code, "retryable": retryable, "source": source}
    assert record["error"] == {**obs["error"], "subcode": obs["error"].get("subcode")}
    assert record["status"] == ("REJECTED" if status == "rejected" else "FAILED")
    assert record["outputs"] == []


def event(record, code, check, *, enforced=True, action="reject", source="model"):
    entries = record["guard_events" if enforced else "shadow_events"]
    found = [e for e in entries if e["code"] == code and e["check"] == check and e["action"] == action
             and e["source"] == source]
    assert found, record
    assert all(e["enforced"] == enforced and e["source"] == source for e in found)


@pytest.mark.parametrize("group", ["G1", "G2"])
async def test_exception_matrix(isolation_client, group):
    c, covered = isolation_client, {}
    async def create(name, task=0):
        return await c.create(name + "-" + group, task=task, group=group)
    async def segment(token):
        obs = await c.call(token, "seg_building_damage", **SEG)
        assert obs["status"] == "ok", obs
        return obs["result"]["mask_path"]
    def last(token, code):
        record = c.calls(token)[-1]
        covered.setdefault(code, []).append({"scope": record["scope"], "call_id": record["call_id"],
                                            "status": record["status"]})
        return record

    token = await create("e01")
    for alias, args in (("hallucinated_tool", {}), ("calc_div", {"a": True, "b": 1}),
                        ("calc_div", {"a": 1}), ("calc_div", {"a": 1, "b": 2, "extra": 0})):
        obs = await c.call(token, alias, **args)
        record = last(token, "E-01")
        error(obs, record, "E-01")
        event(record, "E-01", "P1")
        assert not record["executed"]

    for classes in ([], [4]):
        token = await create("e02-" + ("empty" if not classes else "invalid"))
        mask = await segment(token)
        obs = await c.call(token, "ras_area", mask_path=mask, classes=classes, pixel_size_m=.3)
        record = last(token, "E-02")
        event(record, "E-02", "P5", enforced=group == "G2")
        if group == "G2":
            error(obs, record, "E-02")
            assert not record["executed"]
        else:
            assert obs["status"] == "ok" and record["resolved_args"]["classes"] == classes
            assert obs["notes"] == [] and record["executed"]

    token = await create("e03")
    mask = await segment(token)
    obs = await c.call(token, "ras_area", mask_path=mask, classes=[3], pixel_size_m=.8)
    record = last(token, "E-03")
    assert obs["status"] == "ok" and record["error"] is None
    event(record, "E-03", "P6", enforced=group == "G2", action="rewrite")
    assert record["llm_raw_args"]["pixel_size_m"] == .8
    assert record["resolved_args"]["pixel_size_m"] == (.3 if group == "G2" else .8)
    assert bool(record["bindings"]) == (group == "G2")
    if group == "G1":
        assert obs["notes"] == []

    token = await create("e04", task=3)
    mask = await segment(token)
    obs = await c.call(token, "ras_area", mask_path=mask, classes=[3], pixel_size_m=.8)
    record = last(token, "E-04")
    event(record, "E-04", "P6", enforced=group == "G2", source="data")
    if group == "G2":
        error(obs, record, "E-04", retryable=False, source="data")
        assert not record["executed"]
    else:
        assert obs["status"] == "ok" and record["resolved_args"]["pixel_size_m"] == .8

    token = await create("e05")
    obs = await c.call(token, "ras_area", mask_path="@s123.mask_path", classes=[3], pixel_size_m=.3)
    record = last(token, "E-05")
    error(obs, record, "E-05")
    event(record, "E-05", "S0")
    assert not record["executed"]

    token = await create("e06")
    obs = await c.call(token, "seg_building_damage", **SEG)
    record = last(token, "E-06")
    error(obs, record, "E-06", status="failed", retryable=False, source="tool")
    assert obs["error"]["subcode"] == "oom" and record["raw_output"]["status"] == "stub"
    event(record, "E-06", "Q1", source="tool")

    token = await create("e07")
    obs = await c.call(token, "seg_building_damage", **SEG)
    record = last(token, "E-07")
    assert obs["status"] == "ok" and obs["artifacts"][0]["valid_empty"] is True
    assert record["error"] is None and record["status"] == "SUCCEEDED"
    event(record, "E-07", "Q3", action="info", source="tool")

    token = await create("e08")
    obs = await c.call(token, "vec_connected_components", vector_path="@in.osm.image_path")
    record = last(token, "E-08")
    assert obs["status"] == "ok" and obs["result"]["mode"] == "raster"
    assert record["error"] is None and record["raw_output"]["vector_error"]
    event(record, "E-08", "Q4", action="warn", source="tool")

    token = await create("e09")
    first = await c.call(token, "seg_building_damage", **SEG)
    prefix = (c.scopes[token] / "calls.jsonl").read_bytes()
    original = c.calls(token)[0]
    response = await c.client.call_tool("seg_building_damage", {"session": token, **SEG})
    assert not response.isError and len(response.content) == 1
    assert response.content[0].text == c.texts[token][0] == canonical_json(first)
    record = last(token, "E-09")
    assert record["status"] == "REPLAYED" and record["idempotent_of"] == original["call_id"]
    assert not record["executed"] and record["outputs"] == [] and record["error"] is None
    assert record["step_idx"] == 1 and record["observation"]["step"] == 0
    assert record["raw_output"] == original["raw_output"] and c.calls(token)[0] == original
    assert (c.scopes[token] / "calls.jsonl").read_bytes().startswith(prefix)
    # No new GuardEvent check ID exists for idempotency; no unrelated Q5 event.
    assert record["guard_events"] == original["guard_events"] == []

    token = await create("e11timeout")
    obs = await c.call(token, "calc_div", a=1, b=2)
    error(obs, last(token, "E-11"), "E-11", status="failed", retryable=False, source="platform")
    assert (await c.call(token, "meta_inspect_scene"))["status"] == "ok"

    for scenario, task, args, source in (("sar", 4, SEG, "model"), ("shape", 5, SEG, "data"),
            ("role", 0, {"pre_image_path": SEG["post_image_path"], "post_image_path": SEG["pre_image_path"]}, "model")):
        token = await create("e13-" + scenario, task=task)
        obs = await c.call(token, "seg_building_damage", **args)
        record = last(token, "E-13")
        event(record, "E-13", "P3" if scenario == "role" else "P2", enforced=group == "G2", source=source)
        if group == "G2":
            error(obs, record, "E-13", source=source)
            assert not record["executed"]
        elif scenario == "shape":
            error(obs, record, "E-06", status="failed", retryable=False, source="tool")
            assert record["executed"]
        else:
            assert obs["status"] == "ok" and record["executed"] and obs["notes"] == []

    token = await create("e14")
    obs = await c.call(token, "seg_building_damage", **SEG)
    record = last(token, "E-14")
    error(obs, record, "E-14", status="failed", retryable=False, source="data")
    event(record, "E-14", "Q1", source="data")

    token = await create("e15")
    obs = await c.call(token, "calc_div", a=1, b=0)
    record = last(token, "E-15")
    event(record, "E-15", "P8", enforced=group == "G2")
    if group == "G2":
        error(obs, record, "E-15")
        assert not record["executed"]
    else:
        assert obs["status"] == "ok" and obs["result"]["ratio"] == 0.0
        assert record["resolved_args"]["b"] == 0 and obs["notes"] == []

    for scenario in ("missing", "old", "shape", "dtype", "values"):
        token = await create("e16" + scenario)
        obs = await c.call(token, "seg_building_damage", **SEG)
        record = last(token, "E-16")
        error(obs, record, "E-16", status="failed", retryable=False, source="tool")
        event(record, "E-16", "Q2", source="tool")
        assert (await c.call(token, "ledger_list_artifacts"))["result"]["artifacts"] == []
        assert not list((c.scopes[token] / "artifacts").rglob("*.*"))

    for code in ("E-12", "E-17"):
        token = await create(code.lower().replace("-", ""))
        evidence = {}
        if code == "E-17":
            div = await c.call(token, "calc_div", a=12, b=1)
            evidence = {"area": f"@s{div['step']}.ratio"}
        obs = await c.call(token, "task_submit_answer", answer={"area": 12}, evidence=evidence)
        record = last(token, code)
        assert obs["status"] == "ok" and obs["result"]["verdict"] == "accepted"
        assert obs["result"]["feedback"] == [] and record["error"] is None
        event(record, code, "A1" if code == "E-12" else "A2", enforced=False)
        submission = SubmitRecord.model_validate_json((c.scopes[token] / "submits.jsonl").read_text(encoding="utf-8"))
        assert submission.verdict == "accepted" and not submission.events
        assert any(e.code == code and not e.enforced for e in submission.shadow_events)
        rejected = await c.call(token, "calc_div", a=2, b=1)
        error(rejected, last(token, "E-11"), "E-11", retryable=False, source="platform")

    # Crash last so the fake's deliberately dead calculate server cannot mask
    # subsequent scenarios. Production restart is covered by stdio tests.
    token = await create("e10")
    obs = await c.call(token, "calc_div", a=1, b=2)
    error(obs, last(token, "E-10"), "E-10", status="failed", retryable=False, source="platform")
    assert (await c.call(token, "meta_inspect_scene"))["status"] == "ok"
    assert set(covered) == {f"E-{i:02}" for i in range(1, 18)}
    (c.gateway.root / "matrix.json").write_text(json.dumps(covered, indent=2), encoding="utf-8", newline="\n")


async def test_answer_enforce_matrix_g3(isolation_client):
    c = isolation_client
    for code in ("E-12", "E-17"):
        token = await c.create("answer-" + code, group="G3")
        evidence = {}
        if code == "E-17":
            await c.call(token, "calc_div", a=12, b=1)
            evidence = {"area": "@s0.ratio"}
        for retries_left in (1, 0, 0):
            obs = await c.call(token, "task_submit_answer", answer={"area": 12}, evidence=evidence)
            record = c.calls(token)[-1]
            expected = "rejected" if len(list((c.scopes[token] / "submits.jsonl").read_text().splitlines())) < 3 else "accepted_unverified"
            assert obs["status"] == "ok" and obs["result"]["verdict"] == expected
            assert obs["result"]["retries_left"] == retries_left and obs["result"]["feedback"]
            assert record["error"] is None and not record["shadow_events"]
            event(record, code, "A1" if code == "E-12" else "A2")
            submissions = [SubmitRecord.model_validate_json(row) for row in
                (c.scopes[token] / "submits.jsonl").read_text(encoding="utf-8").splitlines()]
            assert submissions[-1].verdict == expected and any(e.code == code for e in submissions[-1].events)
        assert (await c.admin.get(f"/admin/sessions/{token}")).json()["state"] == "submitted"
