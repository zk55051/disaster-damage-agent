"""Session-scoped registry and the Q5 publication boundary."""

from pathlib import Path
from typing import TYPE_CHECKING

from ddagent.hashing import sha256_file
from ddagent.ids import call_id, parse_handle
from ddagent.ledger import store as disk
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.session import InputRecord

if TYPE_CHECKING:
    from ddagent.guards.post import PostResult


class HandleRegistry:
    """A view over SessionStore's actual containers, never a second ledger."""

    def __init__(self, inputs: list[InputRecord], artifacts: dict[str, Artifact]) -> None:
        self.inputs, self.artifacts = inputs, artifacts

    def get(self, handle: str) -> InputRecord | Artifact:
        parse_handle(handle)
        if handle in self.artifacts:
            return self.artifacts[handle]
        for record in self.inputs:
            if record.handle == handle:
                return record
        raise ValueError(f"unknown handle: {handle}")

    def register(self, artifacts: list[Artifact]) -> None:
        handles = [a.handle for a in artifacts]
        if len(handles) != len(set(handles)) or any(h in self.artifacts or
                any(r.handle == h for r in self.inputs) for h in handles):
            raise ValueError("duplicate handle")
        for handle in handles:
            parse_handle(handle)
        self.artifacts.update({a.handle: a for a in artifacts})


def commit_outputs(directory: Path, step: int, post: "PostResult") -> tuple[list[Artifact], dict[str, str]]:
    """Q2 has closed every reader; Q5 moves files, then finalizes receipts."""
    records = post.artifacts
    if not records:
        return [], {}
    targets = disk.commit_outputs(directory, call_id(step), [Path(a.path) for a in records])
    # Point every provisional receipt at its destination before any further I/O.
    # Rollback must know the entire moved batch even if the first SHA/stat fails.
    records = [artifact.model_copy(update={"path": str(target)})
               for artifact, target in zip(records, targets, strict=True)]
    mapping = {}
    try:
        for source, artifact, target in zip(post.artifacts, records, targets, strict=True):
            mapping[source.path] = artifact.handle
            artifact.sha256 = sha256_file(target)
            artifact.size_bytes = target.stat().st_size
            mapping[str(target)] = artifact.handle
        return records, mapping
    except BaseException:
        discard_outputs(records, directory)
        raise


def discard_outputs(records: list[Artifact], directory: Path) -> None:
    """Remove only this call's unpublished batch, after validating ownership."""
    parents = set()
    for record in records:
        path = Path(record.path)
        path = disk.child(directory, *path.relative_to(directory).parts)
        path.unlink(missing_ok=True)
        parents.add(path.parent)
    for parent in sorted(parents):
        parent.rmdir()
