"""Reversible faults on individually owned files, never arbitrary data roots."""

import os
from contextlib import contextmanager
from pathlib import Path

from ddagent.hashing import sha256_file_uncached
from ddagent.ledger import store as disk


def snapshot(path: Path) -> dict:
    if not path.exists():
        return {"exists": False, "sha256": None, "mtime_ns": None}
    return {"exists": True, "sha256": sha256_file_uncached(path), "mtime_ns": path.stat().st_mtime_ns}


class OwnedFiles:
    """A fresh workspace grants ownership; disk.child rejects junctions too."""

    def __init__(self, root: Path):
        self.root = Path(os.path.abspath(root))
        if self.root.parent.resolve() != self.root.parent:
            raise ValueError("fault workspace parent was redirected")
        if self.root.exists():
            raise ValueError("fault workspace must be new")
        self.root.mkdir(parents=True, exist_ok=False)
        self.paths: set[Path] = set()

    def check(self, path: Path) -> Path:
        relative = path.absolute().relative_to(self.root)
        return disk.child(self.root, *relative.parts)

    def claim(self, path: Path) -> Path:
        path = self.check(path)
        if path.exists():
            raise ValueError("cannot claim an existing resource")
        self.paths.add(path)
        return path

    def owned(self, path: Path) -> Path:
        path = self.check(path)
        if path not in self.paths:
            raise ValueError("fault target is not owned by this run")
        return path

    @contextmanager
    def hidden(self, path: Path, evidence: dict):
        path = self.owned(path)
        backup = self.check(path.with_name(path.name + ".fault-backup"))
        if backup.exists():
            raise ValueError("backup already exists")
        before = snapshot(path)
        evidence.update(path=str(path), before=before)
        moved = False
        try:
            disk.replace(path, backup)
            moved = True
            evidence["during"] = snapshot(path)
            yield
        finally:
            if moved:
                disk.replace(backup, path)
            evidence.update(after=snapshot(path), backup_exists=backup.exists())
            evidence["restored"] = evidence["after"] == before and not backup.exists()
            if not evidence["restored"]:
                raise RuntimeError("input fault restoration failed")

    @contextmanager
    def old_mask(self, path: Path, payload: bytes, evidence: dict):
        path = self.owned(path)
        before = snapshot(path)
        saved = path.read_bytes() if before["exists"] else None
        stat = path.stat() if before["exists"] else None
        evidence.update(path=str(path), before=before)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            disk.write_bytes(path, payload)
            os.utime(path, ns=(1_000_000_000, 1_000_000_000))
            evidence["seeded"] = snapshot(path)
            yield
        finally:
            if saved is None:
                path.unlink(missing_ok=True)
            else:
                disk.write_bytes(path, saved)
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            evidence["after"] = snapshot(path)
            evidence["restored"] = evidence["after"] == before
            if not evidence["restored"]:
                raise RuntimeError("old mask restoration failed")
