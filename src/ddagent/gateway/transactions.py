"""Internal output journal: an unfinished success must never become visible on restart."""

import re
from pathlib import Path

from ddagent.data.io import json_bytes, read_json
from ddagent.hashing import sha256_bytes
from ddagent.ledger import store as disk
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.errors import GuardEvent, make_error
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.session import Session


def failed_record(record: ToolCallRecord, *, product: bool = False) -> ToolCallRecord:
    error = make_error("E-16", "未完成，写入失败。" if product else "output transaction could not be persisted")
    observation = {"schema_version": "1.0", "status": "failed", "tool": record.tool_alias,
                   "step": record.step_idx, "result": None,
                   "error": error.model_dump(mode="json", exclude_none=True)}
    event = GuardEvent(guard="post", check="Q5", code="E-16", action="reject", enforced=True,
                       source="tool", message=error.message, detail={})
    return record.model_copy(update={"status": "FAILED", "outputs": [], "error": error,
        "observation": observation, "idempotent_of": None, "guard_events": [*record.guard_events, event]})


def begin(directory: Path, record: dict, offset: int, staging: Path | None, product: bool = False) -> Path:
    marker = disk.child(directory, "output_pending.json")
    if marker.exists():
        raise ValueError("an output transaction is already pending")
    calls = disk.child(directory, "calls.jsonl")
    prefix = calls.read_bytes() if calls.exists() else b""
    if len(prefix) != offset:
        raise ValueError("call prefix changed before transaction")
    disk.write_json(marker, {"version": 1, "offset": offset, "prefix_sha256": sha256_bytes(prefix),
        "failed_record": failed_record(ToolCallRecord.model_validate(record), product=product).model_dump(mode="json"),
        "cache_key": record["cache_key"] if staging else None,
        "cache_staging": staging.name if staging else None})
    return marker


def _isolate(source: Path, root: Path, name: str) -> None:
    if not source.exists():
        return
    root.mkdir(exist_ok=True)
    number = 0
    target = disk.child(root, name)
    while target.exists():
        number += 1
        target = disk.child(root, f"{name}-{number}")
    disk.replace(source, target)


def recover(directory: Path, cache_root: Path, session: Session) -> bool:
    """Only a validated journal authorizes rollback; retain original tail as evidence."""
    marker = disk.child(directory, "output_pending.json")
    if not marker.exists():
        return False
    journal = read_json(marker)
    if (not isinstance(journal, dict) or set(journal) != {"version", "offset", "prefix_sha256",
            "failed_record", "cache_key", "cache_staging"} or journal["version"] != 1
            or type(journal["offset"]) is not int or journal["offset"] < 0):
        raise ValueError("invalid output transaction journal")
    failed = ToolCallRecord.model_validate(journal["failed_record"])
    if (failed.status != "FAILED" or failed.outputs or failed.error is None or failed.error.code != "E-16"
            or failed.scope.session != session.session or
            (failed.scope.run_id, failed.scope.task_id, failed.scope.attempt_id) !=
            (session.run_id, session.task_id, session.attempt_id)):
        raise ValueError("output transaction scope mismatch")
    key, staging = journal["cache_key"], journal["cache_staging"]
    if ((key is None) != (staging is None) or
            key is not None and (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key)
                                or not isinstance(staging, str) or not staging.startswith("_pending-"))):
        raise ValueError("invalid output transaction cache scope")
    calls = disk.child(directory, "calls.jsonl")
    original = calls.read_bytes() if calls.exists() else b""
    prefix = original[:journal["offset"]]
    if len(prefix) != journal["offset"] or sha256_bytes(prefix) != journal["prefix_sha256"]:
        raise ValueError("committed call prefix differs from output journal")
    for row in prefix.splitlines():
        previous = ToolCallRecord.model_validate_json(row)
        if previous.call_id == failed.call_id:
            raise ValueError("output journal overlaps committed calls")
    recovery = disk.child(directory, "_output_recovery")
    recovery.mkdir(exist_ok=True)
    evidence = disk.child(recovery, failed.call_id + ".json")
    if not evidence.exists():
        disk.write_json(evidence, {"journal": journal, "original_tail_hex": original[len(prefix):].hex()})
    # Each recovery operation is repeatable if another storage failure interrupts it.
    for filename in ("artifacts.json", "ledger.json"):
        path = disk.child(directory, filename)
        if path.exists():
            artifacts = [Artifact.model_validate(row) for row in read_json(path)]
            disk.write_json(path, [a.model_dump(mode="json") for a in artifacts if a.call_id != failed.call_id])
    _isolate(disk.child(directory, "artifacts", failed.call_id), recovery, failed.call_id + "-files")
    if key is not None:
        quarantine = disk.child(cache_root, "_quarantine")
        target = disk.child(cache_root, key)
        if target.exists():
            # Another session may have committed this same content key after
            # our failed publication. Only isolate the directory we published.
            receipt = read_json(disk.child(target, "receipt.json"))
            if isinstance(receipt, dict) and receipt.get("publication_id") == staging:
                _isolate(target, quarantine, key + "-uncommitted")
        _isolate(disk.child(cache_root, staging), quarantine, staging + "-uncommitted")
    disk.write_bytes(calls, prefix + json_bytes(failed.model_dump(mode="json")))
    marker.unlink()
    return True
