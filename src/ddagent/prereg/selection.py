"""Explicit, private preregistration identities shared by all run entry points."""

from pathlib import Path

from ddagent.data.io import read_json
from ddagent.hashing import sha256_file_uncached


def select(root: Path, configured: Path, selected: str | Path | None = None) -> Path:
    path = Path(selected) if selected is not None else configured
    path = (path if path.is_absolute() else root / path).resolve()
    if not path.is_relative_to(root.resolve()) or path.suffix != ".json":
        raise ValueError("preregistration must be a JSON file inside the project")
    return path


def identity(root: Path, path: Path) -> dict:
    record = read_json(path)
    return {"path": path.relative_to(root.resolve()).as_posix(),
            "sha256": sha256_file_uncached(path), "version": record.get("version", "legacy"),
            "stage1_sha256": record["stage1_sha256"], "revision": record.get("revision")}


def check_parent(root: Path, record: dict) -> None:
    if "revision" not in record:
        if "version" in record:
            raise ValueError("version requires parent audit")
        return
    audit = record["revision"]
    parent = select(root, root / audit["parent_path"])
    old = read_json(parent)
    if (sha256_file_uncached(parent) != audit["parent_sha256"] or
            old["stage1"] != record["stage1"] or old["stage1_sha256"] != record["stage1_sha256"] or
            not audit["reason"].strip() or audit["result_disposition"] != "invalidated_requires_rerun" or
            not isinstance(audit["supersedes_runs"], list) or not record["version"]):
        raise ValueError("invalid revision audit or changed stage 1")
