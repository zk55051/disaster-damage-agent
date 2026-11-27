"""Fallback provenance files participate in synthetic answer transaction recovery."""

import base64
import json

import pytest

from ddagent.gateway import answer_transactions
from ddagent.gateway.fallback_provenance import derive_last_submit
from ddagent.gateway.sessions import SessionStore
from ddagent.gateway.submission import submit
from ddagent.ledger import store as disk
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.errors import ErrorObject

pytestmark = pytest.mark.anyio
OLD_BYTES = b'{ "raw_text": "older \\u00e9", "strategy": "historical" }\r\n'


def read_or_none(path):
    return path.read_bytes() if path.exists() else None


async def prepared(c, *, prior):
    session = await c.create()
    await c.chain(session)
    rejected = await c.call(session, "task_submit_answer", answer={"area": 77}, evidence={})
    assert rejected["result"]["verdict"] == "rejected"
    directory = c.store.directory(session)
    if prior is not None:
        disk.write_bytes(directory / "fallback.json", prior)
    return session, directory


@pytest.mark.parametrize("prior", [None, OLD_BYTES])
@pytest.mark.parametrize("failure", ["bundle", "html", "submits", "calls", "fallback", "session", "marker"])
async def test_fallback_publication_failures_restore_original_state(answer_gateway, monkeypatch, prior, failure):
    c = answer_gateway
    session, directory = await prepared(c, prior=prior)
    originals = {name: read_or_none(directory / name) for name in
                 ("calls.jsonl", "submits.jsonl", "fallback.json", "inputs.json", "public_task.json")}
    original_write, original_bytes, original_append = disk.write_json, disk.write_bytes, disk.append_jsonl
    original_persist, original_unlink = c.store.persist, type(directory).unlink

    def write(path, value):
        if (path.name == "bundle.json" and failure == "bundle"
                or path.name == "fallback.json" and failure == "fallback"):
            # Exercise failure after publication, not just before a write.
            original_write(path, value)
            raise OSError("synthetic published JSON failure")
        return original_write(path, value)

    def write_bytes(path, value):
        if path.name == "index.html" and failure == "html":
            original_bytes(path, value)
            raise OSError("synthetic published HTML failure")
        return original_bytes(path, value)

    def append(path, value):
        if ((path.name == "submits.jsonl" and failure == "submits")
                or (path.name == "calls.jsonl" and failure == "calls" and value["status"] == "SUCCEEDED")):
            original_append(path, value)
            raise OSError("synthetic appended receipt failure")
        return original_append(path, value)

    def persist(value):
        if value.state == "submitted" and failure == "session":
            original_persist(value)
            raise OSError("synthetic published state failure")
        return original_persist(value)

    def unlink(path, *args, **kwargs):
        if path.name == "answer_pending.json" and failure == "marker":
            raise OSError("synthetic marker removal failure")
        return original_unlink(path, *args, **kwargs)

    step = session.next_step
    session.next_step += 1
    with monkeypatch.context() as patch:
        patch.setattr(disk, "write_json", write)
        patch.setattr(disk, "write_bytes", write_bytes)
        patch.setattr(disk, "append_jsonl", append)
        patch.setattr(c.store, "persist", persist)
        patch.setattr(type(directory), "unlink", unlink)
        with pytest.raises(OSError, match="answer transaction"):
            submit(c.store, session, {"area": None}, {"area": "reason:synthetic"},
                   submitted_by="fallback", raw_text="synthetic candidate", step=step)
    for name, original in originals.items():
        assert read_or_none(directory / name) == original
    assert not (directory / "evidence").exists()
    assert all(row.verdict == "rejected" for row in c.store.submits[session.session])
    if failure == "marker":
        assert (directory / "answer_pending.json").exists()
    else:
        assert not (directory / "answer_pending.json").exists()
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    assert fresh.get(session.session).state == "infra_aborted"
    assert all(row.verdict == "rejected" for row in fresh.submits[session.session])
    assert not (directory / "answer_pending.json").exists()
    assert read_or_none(directory / "fallback.json") == prior


@pytest.mark.parametrize("prior", [None, b"\x00\xff exact previous bytes\r\n"])
async def test_journal_captures_raw_bytes_before_any_fallback_publication(answer_gateway, prior):
    session, directory = await prepared(answer_gateway, prior=prior)
    marker = answer_transactions.begin(directory, session)
    journal = json.loads(marker.read_text(encoding="utf-8"))
    assert journal["journal_version"] == 2
    assert journal["fallback_before"]["exists"] is (prior is not None)
    if prior is not None:
        assert base64.b64decode(journal["fallback_before"]["bytes_base64"]) == prior
    else:
        assert journal["fallback_before"] == {"exists": False, "bytes_base64": None, "sha256": None}
    disk.write_bytes(directory / "fallback.json", b'new failed fallback provenance')
    restored = answer_transactions.recover(directory)
    assert restored.state == "open"
    assert read_or_none(directory / "fallback.json") == prior
    failed = next((directory / "_answer_recovery").glob("*/fallback.json"))
    assert failed.read_bytes() == b'new failed fallback provenance'
    assert answer_transactions.recover(directory) is None


@pytest.mark.parametrize("prior,failure", [(None, "archive"), (OLD_BYTES, "archive"), (OLD_BYTES, "restore"),
                                            (None, "remove"), (None, "state"), (OLD_BYTES, "state"),
                                            (None, "marker"), (OLD_BYTES, "marker"),
                                            (OLD_BYTES, "restore_calls"), (None, "restore_submits"),
                                            (OLD_BYTES, "evidence_move")])
async def test_recovery_failure_retains_pending_and_restart_finishes(answer_gateway, monkeypatch, prior, failure):
    c = answer_gateway
    session, directory = await prepared(c, prior=prior)
    old_calls = (directory / "calls.jsonl").read_bytes()
    old_submits = (directory / "submits.jsonl").read_bytes()
    marker = answer_transactions.begin(directory, session)
    disk.write_bytes(directory / "fallback.json", b'{"strategy":"failed-uncommitted"}')
    (directory / "evidence").mkdir()
    disk.write_bytes(directory / "evidence/bundle.json", b'{"uncommitted":true}')
    original_write, original_bytes, original_unlink = disk.write_json, disk.write_bytes, type(directory).unlink
    original_replace = disk.replace

    def write_bytes(path, data):
        if path.parent == directory and path.name == {
                "restore_calls": "calls.jsonl", "restore_submits": "submits.jsonl"}.get(failure):
            raise OSError("synthetic ledger-prefix recovery failure")
        if path.name == "fallback.json" and (
                failure == "archive" and path.parent.name.startswith("answer-")
                or failure == "restore" and path.parent == directory):
            raise OSError("synthetic fallback recovery failure")
        return original_bytes(path, data)

    def write(path, value):
        if path.name == "session.json" and failure == "state":
            raise OSError("synthetic recovered state failure")
        return original_write(path, value)

    def unlink(path, *args, **kwargs):
        if (path.name == "fallback.json" and failure == "remove"
                or path.name == "answer_pending.json" and failure == "marker"):
            raise OSError("synthetic recovery removal failure")
        return original_unlink(path, *args, **kwargs)

    def replace(source, target):
        if source == directory / "evidence" and failure == "evidence_move":
            raise OSError("synthetic evidence recovery failure")
        return original_replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(disk, "write_bytes", write_bytes)
        patch.setattr(disk, "write_json", write)
        patch.setattr(type(directory), "unlink", unlink)
        patch.setattr(disk, "replace", replace)
        with pytest.raises(OSError, match="synthetic"):
            answer_transactions.recover(directory)
        assert marker.exists()
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    assert fresh.get(session.session).state == "infra_aborted"
    assert not marker.exists()
    assert (directory / "calls.jsonl").read_bytes() == old_calls
    assert (directory / "submits.jsonl").read_bytes() == old_submits
    assert read_or_none(directory / "fallback.json") == prior
    assert not (directory / "evidence").exists()
    assert next((directory / "_answer_recovery").glob("*/bundle.json"), None) is None
    assert next((directory / "_answer_recovery").glob("*/evidence/bundle.json")).read_bytes() == b'{"uncommitted":true}'


@pytest.mark.parametrize("corrupt", ["unknown_version", "boolean_version", "bad_base64", "bad_hash", "missing_snapshot"])
async def test_invalid_new_journal_refuses_before_mutating_files(answer_gateway, corrupt):
    session, directory = await prepared(answer_gateway, prior=OLD_BYTES)
    marker = answer_transactions.begin(directory, session)
    journal = json.loads(marker.read_text(encoding="utf-8"))
    if corrupt == "unknown_version":
        journal["journal_version"] = 3
    elif corrupt == "boolean_version":
        journal["journal_version"] = True
    elif corrupt == "bad_base64":
        journal["fallback_before"]["bytes_base64"] = "not@base64"
    elif corrupt == "bad_hash":
        journal["fallback_before"]["sha256"] = "0" * 64
    else:
        journal.pop("fallback_before")
    disk.write_json(marker, journal)
    disk.write_bytes(directory / "fallback.json", b'failed provenance')
    original = {name: read_or_none(directory / name) for name in ("fallback.json", "calls.jsonl", "submits.jsonl", "session.json")}
    with pytest.raises(ValueError):
        answer_transactions.recover(directory)
    assert marker.exists()
    assert original == {name: read_or_none(directory / name) for name in original}
    assert not (directory / "_answer_recovery").exists()


async def test_legacy_journal_keeps_historical_unknown_fallback_state(answer_gateway):
    session, directory = await prepared(answer_gateway, prior=OLD_BYTES)
    marker = answer_transactions.begin(directory, session)
    journal = json.loads(marker.read_text(encoding="utf-8"))
    journal.pop("journal_version")
    journal.pop("fallback_before")
    disk.write_json(marker, journal)
    disk.write_bytes(directory / "fallback.json", b'legacy unknown prior provenance')
    assert answer_transactions.recover(directory).state == "open"
    assert (directory / "fallback.json").read_bytes() == b'legacy unknown prior provenance'
    assert not marker.exists()


async def test_fallback_recovery_does_not_modify_other_session(answer_gateway):
    c = answer_gateway
    session, directory = await prepared(c, prior=OLD_BYTES)
    other = await c.create(run="unrelated")
    other_directory = c.store.directory(other)
    disk.write_bytes(other_directory / "fallback.json", b'other original')
    other_bytes = {p.name: p.read_bytes() for p in other_directory.iterdir() if p.is_file()}
    answer_transactions.begin(directory, session)
    disk.write_bytes(directory / "fallback.json", b'failed provenance')
    assert answer_transactions.recover(directory).state == "open"
    assert (directory / "fallback.json").read_bytes() == OLD_BYTES
    assert {p.name: p.read_bytes() for p in other_directory.iterdir() if p.is_file()} == other_bytes


async def test_recovery_keeps_durable_e16_but_withdraws_provisional_success(answer_gateway):
    c = answer_gateway
    session, directory = await prepared(c, prior=OLD_BYTES)
    prefix = (directory / "calls.jsonl").read_bytes()
    step = session.next_step
    session.next_step += 1
    marker = answer_transactions.begin(directory, session)
    previous = c.store.calls[session.session][-1]
    provisional = previous.model_copy(deep=True, update={"call_id": f"c-{step:04d}", "step_idx": step,
                                                       "status": "SUCCEEDED"})
    error = ErrorObject(code="E-16", message="synthetic durable write failure", source="tool", retryable=False)
    failure = provisional.model_copy(deep=True, update={"status": "FAILED", "error": error,
        "observation": {"schema_version": "1.0", "status": "failed", "tool": "task_submit_answer",
                        "step": step, "artifacts": [], "notes": [], "error": error.model_dump(mode="json")}})
    disk.append_jsonl(directory / "calls.jsonl", provisional.model_dump(mode="json"))
    disk.append_jsonl(directory / "calls.jsonl", failure.model_dump(mode="json"))
    disk.write_bytes(directory / "fallback.json", b'failed uncommitted provenance')
    assert answer_transactions.recover(directory).state == "open"
    restored = (directory / "calls.jsonl").read_bytes()
    assert restored.startswith(prefix)
    tail = restored[len(prefix):].splitlines()
    assert len(tail) == 1
    kept = ToolCallRecord.model_validate_json(tail[0])
    assert kept.status == "FAILED" and kept.error.code == "E-16" and kept.step_idx == step
    assert not marker.exists() and (directory / "fallback.json").read_bytes() == OLD_BYTES
    failed_tail = next((directory / "_answer_recovery").glob("*/calls.jsonl")).read_bytes()
    assert len(failed_tail.splitlines()) == 2 and b'SUCCEEDED' in failed_tail


async def test_unrelated_failed_fallback_collision_keeps_pending(answer_gateway):
    session, directory = await prepared(answer_gateway, prior=OLD_BYTES)
    marker = answer_transactions.begin(directory, session)
    journal = json.loads(marker.read_text(encoding="utf-8"))
    recovery = directory / "_answer_recovery" / journal["recovery_id"]
    recovery.mkdir(parents=True)
    disk.write_bytes(recovery / "fallback.json", b'different archived failure')
    disk.write_bytes(directory / "fallback.json", b'current uncommitted failure')
    with pytest.raises(ValueError, match="fallback collision"):
        answer_transactions.recover(directory)
    assert marker.exists()
    assert (recovery / "fallback.json").read_bytes() == b'different archived failure'
    assert (directory / "fallback.json").read_bytes() == b'current uncommitted failure'


async def test_published_journal_failure_remains_recoverable(answer_gateway, monkeypatch):
    c = answer_gateway
    session, directory = await prepared(c, prior=OLD_BYTES)
    original = disk.write_json

    def write(path, value):
        original(path, value)
        if path.name == "answer_pending.json":
            raise OSError("synthetic post-publication journal failure")

    with monkeypatch.context() as patch:
        patch.setattr(disk, "write_json", write)
        with pytest.raises(OSError, match="journal failure"):
            answer_transactions.begin(directory, session)
    assert (directory / "answer_pending.json").exists()
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    assert fresh.get(session.session).state == "infra_aborted"
    assert not (directory / "answer_pending.json").exists()
    assert (directory / "fallback.json").read_bytes() == OLD_BYTES


@pytest.mark.parametrize("prior", [None, OLD_BYTES])
async def test_authoritative_provenance_and_bundle_roll_back_together(answer_gateway, monkeypatch, prior):
    c = answer_gateway
    session, directory = await prepared(c, prior=prior)
    selected = derive_last_submit(session, c.store.calls[session.session], c.store.submits[session.session],
                                  c.store.calls[session.session][-1].call_id)
    original_persist = c.store.persist

    def persist(value):
        if value.state == "submitted":
            original_persist(value)
            raise OSError("synthetic state failure after provenance was published")
        return original_persist(value)

    with monkeypatch.context() as patch:
        patch.setattr(c.store, "persist", persist)
        with pytest.raises(OSError, match="answer transaction"):
            submit(c.store, session, selected.answer, selected.evidence, submitted_by="fallback",
                   raw_text="synthetic original content", fallback_provenance=selected.provenance)
    assert session.state == "open" and not (directory / "evidence").exists()
    assert read_or_none(directory / "fallback.json") == prior
    recovery = next((directory / "_answer_recovery").iterdir())
    failed_fallback = json.loads((recovery / "fallback.json").read_text(encoding="utf-8"))
    assert failed_fallback == {"raw_text": "synthetic original content", **selected.provenance}
    failed_bundle = json.loads((recovery / "evidence/bundle.json").read_text(encoding="utf-8"))
    assert failed_bundle["fallback_provenance"] == selected.provenance
    assert failed_bundle["verdict"] == "accepted_unverified"
    assert len(c.store.submits[session.session]) == 1 and c.store.submits[session.session][0].verdict == "rejected"
    fresh = SessionStore(c.config, c.paths)
    fresh.load()
    assert fresh.get(session.session).state == "infra_aborted"
    assert read_or_none(directory / "fallback.json") == prior
    assert all(record.verdict == "rejected" for record in fresh.submits[session.session])


async def test_committed_authoritative_fallback_remains_bound_on_close(answer_gateway):
    c = answer_gateway
    session, directory = await prepared(c, prior=None)
    selected = derive_last_submit(session, c.store.calls[session.session], c.store.submits[session.session],
                                  c.store.calls[session.session][-1].call_id)
    receipt, observation = submit(c.store, session, selected.answer, selected.evidence, submitted_by="fallback",
                                  raw_text="synthetic original content", fallback_provenance=selected.provenance)
    assert receipt.verdict == observation["result"]["verdict"] == "accepted_unverified"
    assert session.state == "submitted" and session.submitted_by == "fallback"
    fallback = (directory / "fallback.json").read_bytes()
    assert json.loads(fallback) == {"raw_text": "synthetic original content", **selected.provenance}
    bundle = json.loads((directory / "evidence/bundle.json").read_text(encoding="utf-8"))
    assert bundle["fallback_provenance"] == selected.provenance and bundle["answer"] == selected.answer
    assert not (directory / "answer_pending.json").exists()
    await c.store.close(session.session, "done")
    assert (directory / "fallback.json").read_bytes() == fallback
    replay = json.loads((directory / "replay_record.json").read_text(encoding="utf-8"))
    assert replay["final"]["answer"] == selected.answer
    assert replay["final"]["verdict"] == "accepted_unverified"
