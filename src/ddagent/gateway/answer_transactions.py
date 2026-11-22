"""Rollback journal for answer/call/state/evidence publication, not a public schema."""

from pathlib import Path

from ddagent.data.io import json_bytes, read_json
from ddagent.hashing import sha256_bytes
from ddagent.ledger import store as disk
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.session import Session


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
    disk.write_json(marker, {"session": session.model_dump(mode="json"), "prefixes": prefixes,
                             "recovery_id": f"answer-{number:04d}"})
    return marker


def recover(directory: Path) -> Session | None:
    marker = disk.child(directory, "answer_pending.json")
    if not marker.exists():
        return None
    journal = read_json(marker)
    before = Session.model_validate(journal["session"])
    current = Session.model_validate(read_json(disk.child(directory, "session.json")))
    if ((before.run_id, before.task_id, before.attempt_id, before.session) !=
            (current.run_id, current.task_id, current.attempt_id, current.session) or before.state != "open" or
            set(journal["prefixes"]) != {"calls.jsonl", "submits.jsonl"}):
        raise ValueError("answer transaction scope mismatch")
    recovery = disk.child(directory, "_answer_recovery", journal["recovery_id"])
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
