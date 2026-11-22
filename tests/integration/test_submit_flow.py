"""Submission state/receipts and actual persistence fault recovery."""

import json

import pytest

from ddagent.gateway.sessions import SessionStore
from ddagent.gateway.submission import submit
from ddagent.ledger import store as disk
from ddagent.schemas.replay import ReplayRecord
from ddagent.schemas.submit import SubmitRecord

pytestmark = pytest.mark.anyio


async def test_reject_repair_accept_close(answer_gateway):
    c = answer_gateway
    s = await c.create()
    bad = await c.call(s, "task_submit_answer", answer={"area": 25}, evidence={})
    assert bad["result"]["verdict"] == "rejected" and s.answer_retries_left == 1 and s.state == "open"
    value, ref = await c.chain(s)
    good = await c.call(s, "task_submit_answer", answer={"area": 999}, evidence={"area": ref})
    assert good["result"]["verdict"] == "accepted" and good["result"]["evidence_url"]
    assert s.state == "submitted"
    directory = c.store.directory(s)
    rows = [SubmitRecord.model_validate_json(r) for r in (directory / "submits.jsonl").read_text().splitlines()]
    assert rows[-1].answer == {"area": value} and rows[-1].rewritten["area"].to == value
    for alias, args in (("task_submit_answer", {"answer": {}, "evidence": {}}), ("ledger_list_artifacts", {})):
        result = await c.call(s, alias, **args)
        assert result["error"]["code"] == "E-11" and result["error"]["message"] == "session already submitted"
    with pytest.raises(ValueError, match="already been accepted"):
        submit(c.store, s, {"area": 0}, None, submitted_by="fallback")
    await c.store.close(s.session, "done")
    replay = ReplayRecord.model_validate_json((directory / "replay_record.json").read_text())
    assert replay.final.answer == {"area": value} and replay.final.submitted_by == "agent"
    assert replay.state == "closed" and replay.llm.prompt_tokens is None and replay.env.dora_inference_patch == "none"
    stable = (directory / "replay_record.json").read_bytes()
    await c.store.close(s.session, "done")
    assert (directory / "replay_record.json").read_bytes() == stable


@pytest.mark.parametrize("group", ["G1", "G2"])
async def test_shadow_keeps_original_answer(answer_gateway, group):
    c = answer_gateway
    s = await c.create(group)
    _, ref = await c.chain(s)
    result = await c.call(s, "task_submit_answer", answer={"area": 999}, evidence={"area": ref})
    assert result["result"]["verdict"] == "accepted" and result["result"]["feedback"] == []
    row = c.store.submits[s.session][-1]
    assert row.answer == {"area": 999} and not row.rewritten and row.shadow_events and not row.events
    assert all(not e.enforced for e in row.shadow_events) and s.answer_retries_left == 2


async def test_accepted_unverified_after_two_retries(answer_gateway):
    c = answer_gateway
    s = await c.create()
    for expected in ("rejected", "rejected", "accepted_unverified"):
        result = await c.call(s, "task_submit_answer", answer={"area": 12}, evidence={})
        assert result["result"]["verdict"] == expected
    assert s.answer_retries_left == 0 and s.state == "submitted"


@pytest.mark.parametrize("failure", ["bundle", "html", "submits", "calls", "session", "marker", "overlay", "template", "env"])
async def test_submit_transaction_failure_never_publishes_success(answer_gateway, monkeypatch, failure):
    c = answer_gateway
    s = await c.create()
    value, ref = await c.chain(s)
    write, append, persist, unlink = disk.write_json, disk.append_jsonl, c.store.persist, type(c.paths.runs_root).unlink
    def write_fault(path, data):
        if path.name == "bundle.json" and failure == "bundle":
            raise OSError("synthetic bundle failure")
        return write(path, data)
    def append_fault(path, data):
        if path.name == {"submits": "submits.jsonl", "calls": "calls.jsonl"}.get(failure) and (
                path.name != "calls.jsonl" or data["status"] == "SUCCEEDED"):
            raise OSError("synthetic receipt failure")
        return append(path, data)
    def persist_fault(session):
        if session.state == "submitted" and failure == "session":
            raise OSError("synthetic state failure")
        return persist(session)
    def unlink_fault(path, *a, **kw):
        if path.name == "answer_pending.json" and failure == "marker":
            raise OSError("synthetic finalize failure")
        return unlink(path, *a, **kw)
    original_bytes = disk.write_bytes
    def bytes_fault(path, data):
        if path.name == "index.html" and failure == "html":
            raise OSError("synthetic template storage failure")
        return original_bytes(path, data)
    with monkeypatch.context() as patch:
        from jinja2 import TemplateNotFound

        from ddagent.gateway import evidence
        def rendering_fault(*a, **kw):
            raise TemplateNotFound("synthetic template failure")
        def source_fault(*a, **kw):
            raise OSError("synthetic overlay failure")
        if failure == "template":
            patch.setattr(evidence.Environment, "get_template", rendering_fault)
        if failure == "overlay":
            patch.setattr(evidence, "render_overlay", source_fault)
        if failure == "env":
            patch.setattr(c.store.environment, "get", source_fault)
        patch.setattr(disk, "write_json", write_fault)
        patch.setattr(disk, "append_jsonl", append_fault)
        patch.setattr(c.store, "persist", persist_fault)
        patch.setattr(type(c.paths.runs_root), "unlink", unlink_fault)
        patch.setattr(disk, "write_bytes", bytes_fault)
        result = await c.call(s, "task_submit_answer", answer={"area": value}, evidence={"area": ref})
    assert result["status"] == "failed" and result["error"]["code"] == "E-16"
    assert "evidence_url" not in json.dumps(result) and not c.store.submits[s.session]
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    assert fresh.get(s.session).state == "infra_aborted" and not fresh.submits[s.session]
    assert not (c.store.directory(s) / "evidence").exists()
    assert fresh.calls[s.session][-1].status == "FAILED"


@pytest.mark.parametrize("failure", ["state", "fallback_text"])
async def test_two_fallback_storage_failures_and_restart(answer_gateway, monkeypatch, failure):
    c = answer_gateway
    s = await c.create()
    persist = c.store.persist
    write = disk.write_json
    def fail(state):
        if state.state == "submitted" and failure == "state":
            raise OSError("synthetic submitted state failure")
        return persist(state)
    def fail_text(path, value):
        if path.name == "fallback.json" and failure == "fallback_text":
            raise OSError("synthetic fallback text failure")
        return write(path, value)
    with monkeypatch.context() as patch:
        patch.setattr(c.store, "persist", fail)
        patch.setattr(disk, "write_json", fail_text)
        for _ in range(2):
            with pytest.raises(OSError):
                submit(c.store, s, {"area": None}, {"area": "reason:synthetic missing input"}, submitted_by="fallback")
            assert s.state == "open"
    directory = c.store.directory(s)
    assert not (directory / "answer_pending.json").exists()
    assert len(list((directory / "_answer_recovery").glob("*/evidence/index.html"))) == 2
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    assert fresh.get(s.session).state == "infra_aborted"


async def test_usage_storage_failure_does_not_update_memory(answer_gateway, monkeypatch):
    import httpx
    from starlette.applications import Starlette

    from ddagent.gateway.admin import routes
    c = answer_gateway
    s = await c.create()
    write = disk.write_json
    def fail(path, value):
        if path.name == "llm_usage.json":
            raise OSError("synthetic usage failure")
        return write(path, value)
    app = Starlette(routes=routes(c.store))
    with monkeypatch.context() as patch:
        patch.setattr(disk, "write_json", fail)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as client:
            reply = await client.post(f"/admin/sessions/{s.session}/llm_usage", json={"prompt_tokens": 17})
            assert reply.status_code == 503
    assert c.store.usage[s.session].prompt_tokens is None


@pytest.mark.parametrize("failure", ["replay", "index"])
async def test_close_storage_failure_retry(answer_gateway, monkeypatch, failure):
    c = answer_gateway
    s = await c.create()
    original_write, original_append = disk.write_json, disk.append_jsonl
    def write(path, data):
        if path.name == "replay_record.json" and failure == "replay":
            raise OSError("synthetic close failure")
        return original_write(path, data)
    def append(path, data):
        if path.name == "index.jsonl" and failure == "index":
            raise OSError("synthetic index failure")
        return original_append(path, data)
    with monkeypatch.context() as patch:
        patch.setattr(disk, "write_json", write)
        patch.setattr(disk, "append_jsonl", append)
        with pytest.raises(OSError):
            await c.store.close(s.session, "aborted")
    await c.store.close(s.session, "aborted")
    assert ReplayRecord.model_validate_json((c.store.directory(s) / "replay_record.json").read_text()).state == "aborted"
    assert len((c.paths.runs_root / s.run_id / "index.jsonl").read_text().splitlines()) == 1
