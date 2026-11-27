"""Rollback journal for answer/call/state/evidence publication, not a public schema."""

import base64
import binascii
from pathlib import Path

from ddagent.data.io import json_bytes, read_json
from ddagent.hashing import sha256_bytes
from ddagent.ledger import store as disk
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.session import Session


def _fallback_snapshot(directory: Path) -> dict:
    path = disk.child(directory, "fallback.json")
    if not path.exists():
        return {"exists": False, "bytes_base64": None, "sha256": None}
    data = path.read_bytes()
    return {"exists": True, "bytes_base64": base64.b64encode(data).decode("ascii"),
            "sha256": sha256_bytes(data)}


def _fallback_before(journal: dict) -> tuple[bool, bytes] | None:
    """Validate v2 before mutation; legacy journals cannot identify old fallback bytes."""
    if "journal_version" not in journal:
        if "fallback_before" in journal:
            raise ValueError("answer transaction journal version missing")
        return None
    if type(journal["journal_version"]) is not int or journal["journal_version"] != 2:
        raise ValueError("unsupported answer transaction journal version")
    snapshot = journal.get("fallback_before")
    if (not isinstance(snapshot, dict) or set(snapshot) != {"exists", "bytes_base64", "sha256"}
            or type(snapshot["exists"]) is not bool):
        raise ValueError("invalid fallback transaction snapshot")
    if not snapshot["exists"]:
        if snapshot["bytes_base64"] is not None or snapshot["sha256"] is not None:
            raise ValueError("invalid absent fallback transaction snapshot")
        return False, b""
    try:
        if not isinstance(snapshot["bytes_base64"], str):
            raise ValueError("invalid fallback transaction bytes")
        data = base64.b64decode(snapshot["bytes_base64"], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("invalid fallback transaction bytes") from exc
    if sha256_bytes(data) != snapshot["sha256"]:
        raise ValueError("fallback transaction snapshot hash mismatch")
    return True, data


def _restore_fallback(directory: Path, recovery: Path, before: tuple[bool, bytes] | None) -> None:
    # A legacy pending record has no trustworthy prior fallback state. Keep its
    # old recovery semantics instead of guessing that the file was absent.
    if before is None:
        return
    existed, original = before
    path = disk.child(directory, "fallback.json")
    current = path.read_bytes() if path.exists() else None
    if current is not None and (not existed or current != original):
        failed = disk.child(recovery, "fallback.json")
        if failed.exists():
            if failed.read_bytes() != current:
                raise ValueError("answer recovery fallback collision")
        else:
            disk.write_bytes(failed, current)
    if existed:
        if current != original:
            disk.write_bytes(path, original)
    elif current is not None:
        path.unlink()


def begin(directory: Path, session: Session) -> Path:
    marker = disk.child(directory, "answer_pending.json")
    if marker.exists():
        raise ValueError("unfinished answer transaction")
    prefixes = {}
    for name in ("calls.jsonl", "submits.jsonl"):
        path = disk.child(directory, name)
        data = path.read_bytes() if path.exists() else b""
        prefixes[name] = {"offset": len(data), "sha256": sha256_bytes(data)}
    recovery = disk.child(directory, "_answer_recovery")
    number = 0
    while disk.child(recovery, f"answer-{number:04d}").exists():
        number += 1
    fallback = _fallback_snapshot(directory)
    disk.write_json(marker, {"journal_version": 2, "fallback_before": fallback,
                             "session": session.model_dump(mode="json"), "prefixes": prefixes,
                             "recovery_id": f"answer-{number:04d}"})
    return marker


def recover(directory: Path) -> Session | None:
    marker = disk.child(directory, "answer_pending.json")
    if not marker.exists():
        return None
    journal = read_json(marker)
    fallback = _fallback_before(journal)
    before = Session.model_validate(journal["session"])
    current = Session.model_validate(read_json(disk.child(directory, "session.json")))
    if ((before.run_id, before.task_id, before.attempt_id, before.session) !=
            (current.run_id, current.task_id, current.attempt_id, current.session) or before.state != "open" or
            set(journal["prefixes"]) != {"calls.jsonl", "submits.jsonl"}):
        raise ValueError("answer transaction scope mismatch")
    recovery = disk.child(directory, "_answer_recovery", journal["recovery_id"])
    # Validate every committed prefix before altering any transaction member.
    for name, prefix in journal["prefixes"].items():
        path = disk.child(directory, name)
        data = path.read_bytes() if path.exists() else b""
        offset = prefix["offset"]
        if type(offset) is not int or offset < 0 or len(data) < offset or sha256_bytes(data[:offset]) != prefix["sha256"]:
            raise ValueError("committed answer prefix differs from journal")
    recovery.mkdir(parents=True, exist_ok=True)
    for name, prefix in journal["prefixes"].items():
        path = disk.child(directory, name)
        data = path.read_bytes() if path.exists() else b""
        offset = prefix["offset"]
        if type(offset) is not int or offset < 0 or len(data) < offset or sha256_bytes(data[:offset]) != prefix["sha256"]:
            raise ValueError("committed answer prefix differs from journal")
        if len(data) > offset:
            tail = disk.child(recovery, name)
            if not tail.exists():
                disk.write_bytes(tail, data[offset:])
        restored = data[:offset]
        if name == "calls.jsonl":
            # If rollback itself failed, executor may already have durably
            # returned an E-16 failure. Preserve that scoped failure, never the
            # provisional SUCCEEDED answer row withdrawn by this journal.
            for row in data[offset:].splitlines():
                try:
                    call = ToolCallRecord.model_validate_json(row)
                except ValueError:
                    continue  # Exact original tail is retained above.
                if (call.scope.session == before.session and call.scope.run_id == before.run_id and
                        call.scope.task_id == before.task_id and call.scope.attempt_id == before.attempt_id and
                        call.step_idx == before.next_step - 1 and call.status == "FAILED" and
                        call.tool == "gateway.task_submit_answer" and call.error and call.error.code == "E-16" and
                        not call.outputs):
                    restored = data[:offset] + json_bytes(call.model_dump(mode="json"))
        disk.write_bytes(path, restored)
    _restore_fallback(directory, recovery, fallback)
    # Retain failed evidence for diagnostics, never in the public evidence path.
    evidence = disk.child(directory, "evidence")
    if evidence.exists():
        target = disk.child(recovery, "evidence")
        if target.exists():
            raise ValueError("answer recovery evidence collision")
        disk.replace(evidence, target)
    disk.write_json(disk.child(directory, "session.json"), before.model_dump(mode="json"))
    marker.unlink()
    return before
