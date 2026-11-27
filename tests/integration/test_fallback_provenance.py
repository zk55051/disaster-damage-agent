"""Private last-submit fallback keeps complete synthetic objects and provenance."""

import json
from contextlib import asynccontextmanager

import httpx
import pytest
from starlette.applications import Starlette

from ddagent.gateway.admin import routes
from ddagent.gateway.executor import Executor
from ddagent.gateway.fallback_provenance import LAST_SUBMIT, derive_last_submit, object_sha256
from ddagent.gateway.submission import submit
from ddagent.schemas.calls import Observation
from ddagent.schemas.submit import SubmitRecord

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def admin_client(case):
    app = Starlette(routes=routes(case.store))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        yield client


async def reject(case, session, answer=None, evidence=None):
    result = await case.call(session, "task_submit_answer", answer=answer or {"area": 7}, evidence=evidence or {})
    Observation.model_validate(result)
    assert result["result"]["verdict"] == "rejected"
    return f"c-{result['step']:04d}"


async def fallback(case, session, **payload):
    async with admin_client(case) as client:
        return await client.post(f"/admin/sessions/{session.session}/fallback_submit", json=payload)


def metadata(case, session):
    directory = case.store.directory(session)
    return (json.loads((directory / "fallback.json").read_text(encoding="utf-8")),
            json.loads((directory / "evidence/bundle.json").read_text(encoding="utf-8")))


@pytest.mark.parametrize("rejections", [1, 2])
async def test_derive_complete_last_object_and_preserve_budget(answer_gateway, rejections):
    c = answer_gateway
    s = await c.create()
    source = None
    for index in range(rejections):
        source = await reject(c, s, {"area": 7 + index, "nested": {"selected": index}}, {})
    old_calls = len(c.store.calls[s.session])
    left = s.answer_retries_left
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source)
    assert response.status_code == 200
    result = response.json()
    provenance = result.pop("fallback_provenance")
    receipt = SubmitRecord.model_validate(result)
    assert receipt.answer == {"area": 6 + rejections, "nested": {"selected": rejections - 1}}
    assert receipt.evidence == {} and receipt.submitted_by == "fallback"
    assert receipt.verdict == "accepted_unverified" and receipt.retries_left_after == left == 2 - rejections
    assert s.answer_retries_left == left and len(c.store.calls[s.session]) == old_calls
    assert provenance == {"strategy": LAST_SUBMIT, "source_call_id": source,
                          "source_submit_seq": rejections - 1, "answer_sha256": object_sha256(receipt.answer),
                          "evidence_sha256": object_sha256({}), "forced_unverified": True}
    saved, bundle = metadata(c, s)
    assert saved == {"raw_text": "", **provenance}
    assert bundle["fallback_provenance"] == provenance
    assert bundle["answer"] == receipt.answer and bundle["evidence"] == receipt.evidence
    assert bundle["shadow_events"] and not bundle["events"]
    assert "fallback_from_last_submit" in (c.store.directory(s) / "evidence/index.html").read_text(encoding="utf-8")
    await c.store.close(s.session, "done")
    replay = json.loads((c.store.directory(s) / "replay_record.json").read_text(encoding="utf-8"))
    assert replay["final"]["answer"] == receipt.answer and replay["final"]["submitted_by"] == "fallback"


async def test_raw_answer_is_not_replaced_by_A1_receipt_rewrite(answer_gateway):
    c = answer_gateway
    s = await c.create()
    calculation = await c.call(s, "calc_div", a=2, b=1)
    assert calculation["status"] == "ok"
    source = await reject(c, s, {"area": 999}, {"area": "@s0.ratio"})
    prior = c.store.submits[s.session][-1]
    assert prior.answer == {"area": 2} and prior.rewritten
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source)
    assert response.status_code == 200
    result = response.json()
    assert result["answer"] == {"area": 999} and result["evidence"] == {"area": "@s0.ratio"}
    assert result["rewritten"] == {} and result["verdict"] == "accepted_unverified"
    assert {e["action"] for e in result["shadow_events"]} == {"rewrite", "reject"}


async def test_no_final_violation_still_forces_unverified_without_consuming_budget(answer_gateway):
    c = answer_gateway
    s = await c.create()
    source = await reject(c, s, {"area": 0}, {"area": "@s2.area_m2"})
    await c.chain(s)
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source)
    assert response.status_code == 200
    result = response.json()
    assert result["verdict"] == "accepted_unverified" and result["answer"] == {"area": 0}
    assert result["retries_left_after"] == 1
    assert all(e["action"] != "reject" for e in result["shadow_events"])
    assert result["fallback_provenance"]["forced_unverified"] is True


async def test_invalid_latest_attempt_does_not_replace_last_durable_submit(answer_gateway):
    c = answer_gateway
    s = await c.create()
    source = await reject(c, s)
    invalid = await c.call(s, "task_submit_answer", answer=[], evidence={})
    assert invalid["status"] == "rejected" and invalid["error"]["code"] == "E-01"
    assert len(c.store.submits[s.session]) == 1
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source)
    assert response.status_code == 200 and response.json()["answer"] == {"area": 7}


@pytest.mark.parametrize("payload", [{"answer": {"area": 8}}, {"evidence": {"area": "reason:other"}},
                                     {"answer": None}, {"evidence": None}, {"answer": {"area": 7.0}}])
async def test_caller_objects_must_match_source_as_entire_JSON_objects(answer_gateway, payload):
    c = answer_gateway
    s = await c.create()
    source = await reject(c, s)
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source, **payload)
    assert response.status_code == 400
    assert s.state == "open" and s.answer_retries_left == 1 and len(c.store.submits[s.session]) == 1
    assert not (c.store.directory(s) / "fallback.json").exists()


async def test_identical_whole_caller_payload_is_accepted(answer_gateway):
    c = answer_gateway
    s = await c.create()
    source = await reject(c, s)
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source, answer={"area": 7}, evidence={})
    assert response.status_code == 200
    assert response.json()["answer"] == {"area": 7}


async def test_earlier_same_value_source_and_non_submit_call_are_rejected(answer_gateway):
    c = answer_gateway
    s = await c.create()
    first = await reject(c, s)
    second = await reject(c, s)
    for source in (first, "c-9999"):
        response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source)
        assert response.status_code == 400 and s.state == "open"
    assert (await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=second)).status_code == 200


async def test_cross_session_and_no_receipt_sources_are_rejected(answer_gateway):
    c = answer_gateway
    source_session = await c.create(run="first")
    source = await reject(c, source_session)
    target = await c.create(task=1, run="second")
    response = await fallback(c, target, strategy=LAST_SUBMIT, source_call_id=source)
    assert response.status_code == 400 and target.state == "open" and not c.store.submits[target.session]
    non_submit = await c.call(target, "calc_div", a=1, b=2)
    response = await fallback(c, target, strategy=LAST_SUBMIT, source_call_id=f"c-{non_submit['step']:04d}")
    assert response.status_code == 400 and not c.store.submits[target.session]


@pytest.mark.parametrize("group", ["G1", "G2", "G3"])
async def test_accepted_agent_answer_cannot_be_overwritten_by_strategy(answer_gateway, group):
    c = answer_gateway
    s = await c.create(group=group)
    value, ref = await c.chain(s)
    accepted = await c.call(s, "task_submit_answer", answer={"area": value}, evidence={"area": ref})
    assert accepted["result"]["verdict"] == "accepted"
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=f"c-{accepted['step']:04d}")
    assert response.status_code == 409 and c.store.submits[s.session][-1].submitted_by == "agent"
    assert not (c.store.directory(s) / "fallback.json").exists()


@pytest.mark.parametrize("payload", [{}, {"answer": None}, {"source_call_id": "c-0000", "answer": {}},
                                     {"strategy": LAST_SUBMIT}, {"strategy": "other", "answer": {}},
                                     {"strategy": LAST_SUBMIT, "source_call_id": "../outside"}])
async def test_private_request_validation_rejects_missing_or_untrusted_selection(answer_gateway, payload):
    c = answer_gateway
    s = await c.create()
    assert (await fallback(c, s, **payload)).status_code == 400
    assert s.state == "open" and not c.store.submits[s.session]


async def test_legacy_fallback_keeps_existing_response_and_file_shape(answer_gateway):
    c = answer_gateway
    s = await c.create()
    response = await fallback(c, s, answer={"area": 7}, raw_text='<Answer>{"area":7}</Answer>')
    assert response.status_code == 200
    receipt = SubmitRecord.model_validate(response.json())
    saved, bundle = metadata(c, s)
    assert receipt.answer == {"area": 7} and receipt.evidence is None
    assert saved == {"raw_text": '<Answer>{"area":7}</Answer>'} and "fallback_provenance" not in bundle
    assert "末次提交兜底" not in (c.store.directory(s) / "evidence/index.html").read_text(encoding="utf-8")


async def test_authoritative_source_preserves_redaction_and_does_not_allow_fake_provenance(answer_gateway):
    c = answer_gateway
    # answer_gateway sets its synthetic env after gateway_case constructed the
    # executor. Match production startup: capture secrets after they are set.
    c.executor = Executor(c.config, c.contracts, c.store, c.bridge)
    s = await c.create()
    source = await reject(c, s, {"area": 7, "note": "b" * 48}, {})
    selected = derive_last_submit(s, c.store.calls[s.session], c.store.submits[s.session], source)
    assert selected.answer["note"] == "[redacted]"
    with pytest.raises(ValueError, match="does not match"):
        submit(c.store, s, selected.answer, selected.evidence, submitted_by="fallback",
               fallback_provenance={**selected.provenance, "answer_sha256": "0" * 64})
    assert s.state == "open" and len(c.store.submits[s.session]) == 1
    response = await fallback(c, s, strategy=LAST_SUBMIT, source_call_id=source)
    assert response.status_code == 200 and response.json()["answer"]["note"] == "[redacted]"
    for name in ("fallback.json", "evidence/bundle.json", "evidence/index.html"):
        assert "b" * 48 not in (c.store.directory(s) / name).read_text(encoding="utf-8")
