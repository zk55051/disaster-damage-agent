"""Stable, bounded run archive; never delete or modify the source run.

Archives are export copies, not replay input. Text copies remove session
capabilities and signed URL queries. Manifest hashes cover archived bytes AND
source bytes so that this transformation remains auditable.
"""

import hashlib
import io
import json
import os
import re
import stat
import tarfile
import tempfile
from pathlib import Path

from ddagent.dora_bridge.paths import safe_leaf, unaliased_child
from ddagent.hashing import sha256_file_uncached
from ddagent.ids import SESSION_PATTERN, validate_run_id
from ddagent.ledger import store as disk
from ddagent.ops.redact import (
    ASSIGNMENT,
    AUTHORIZATION,
    BEARER,
    QUERY,
    SECRET_NAME,
    URL,
    environment_secrets,
    remove_url_credentials,
)
from ddagent.timeutil import utc_now_iso

RASTERS = {".tif", ".tiff", ".jp2", ".vrt", ".img", ".npy", ".npz"}
TEXT = {".json", ".jsonl", ".html", ".txt", ".md", ".geojson", ".csv"}
RECORDS = {"session.json", "inputs.json", "public_task.json", "calls.jsonl", "submits.jsonl",
           "ledger.json", "artifacts.json", "replay_record.json", "llm_usage.json", "preregistration_binding.json"}
PRIVATE_NAME = re.compile(r"(?:^|[._-])(?:env|key|keys|secret|secrets|credential|credentials|config|configs)(?:[._-]|$)", re.I)
MAX_TEXT_BYTES = 64 * 1024 * 1024


def checked_path(path: Path) -> Path:
    path = path.absolute()
    current = Path(path.anchor)
    for name in path.parts[1:]:
        current = unaliased_child(current, name)
    return current


def fingerprint(path: Path) -> tuple:
    path = checked_path(path)
    info = path.lstat()
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)) or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1):
        raise ValueError("run contains a nonregular entry")
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def inventory(root: Path, secrets: tuple[str, ...]) -> dict[str, tuple]:
    result = {".": fingerprint(root)}
    def walk(directory):
        for file in sorted(directory.iterdir()):
            safe_leaf(file.name)
            file = disk.child(directory, file.name)
            if (PRIVATE_NAME.search(file.name) or SECRET_NAME.search(file.name)
                    or file.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".yaml", ".yml"}
                    or any(secret in file.name for secret in secrets)):
                raise ValueError("run contains secret or configuration material")
            result[file.relative_to(root).as_posix()] = fingerprint(file)
            if file.is_dir():
                walk(file)
    walk(root)
    return result


def selected(name: str, include_rasters: bool) -> tuple[bool, str]:
    parts = Path(name).parts
    suffix = Path(name).suffix.lower()
    if suffix in RASTERS and not include_rasters:
        return False, "raster_excluded"
    if len(parts) >= 4 and parts[2] == "artifacts" and suffix in {".png", ".jpg", ".jpeg"} and not include_rasters:
        return False, "raster_excluded"
    if parts == ("index.jsonl",):
        return True, "record"
    if len(parts) >= 3 and re.fullmatch(r"a[1-9][0-9]*", parts[1]):
        if len(parts) == 3 and parts[2] in RECORDS:
            return True, "record"
        if len(parts) >= 4 and parts[2] in {"evidence", "artifacts", "runner"}:
            if suffix in TEXT | {".png", ".jpg", ".jpeg", ".gpkg", ".shp", ".shx", ".dbf", ".prj"} | RASTERS:
                return True, "evidence_or_trace"
    return False, "outside_run_record_allowlist"


def export_text(payload: bytes, secrets: tuple[str, ...]) -> bytes:
    text = payload.decode("utf-8")
    # Configurations/credentials are refused rather than silently shipping a
    # masked copy of a real secret file. Signed URLs/session capabilities are
    # expected in legitimate run evidence, and only these are sanitized.
    unsigned = URL.sub(lambda m: m[0].split("?", 1)[0], text)
    unsigned = QUERY.sub(r"\1", unsigned)
    def secret_assignment(match):
        # Token COUNTS/diagnostic booleans/null are ordinary audit data.
        value = match[0][len(match[1]):]
        try:
            decoded = json.loads(value)
        except ValueError:
            decoded = value.strip("'\"")
        return isinstance(decoded, str) and decoded not in {"", "[redacted]", "[REDACTED]"}
    if (any(secret in text for secret in secrets) or BEARER.search(text) or AUTHORIZATION.search(unsigned)
            or "PRIVATE KEY-----" in text or any(secret_assignment(m) for m in ASSIGNMENT.finditer(unsigned))
            or re.search(r"https?://[^/\s]+@", text, re.I)):
        raise ValueError("run text contains credentials")
    text = re.sub(SESSION_PATTERN, lambda m: "session-sha256-" + hashlib.sha256(m[0].encode()).hexdigest(), text)
    return remove_url_credentials(text).encode("utf-8")


def _read(file: Path, expected: tuple) -> bytes:
    if fingerprint(file) != expected:
        raise ValueError("run changed while packing")
    with file.open("rb") as stream:
        payload = stream.read()
        info = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns) != expected:
            raise ValueError("source changed while reading")
    if fingerprint(file) != expected:
        raise ValueError("run changed while packing")
    return payload


class _ScanningReader:
    """Hash streaming raster bytes and detect credentials across chunk edges."""
    def __init__(self, stream, secrets):
        self.stream = stream
        self.needles = [*(secret.encode() for secret in secrets), b"PRIVATE KEY-----"]
        self.overlap = max(map(len, self.needles)) - 1
        self.tail = b""
        self.digest = hashlib.sha256()

    def read(self, size):
        data = self.stream.read(size)
        joined = self.tail + data
        if any(needle in joined for needle in self.needles):
            raise ValueError("binary evidence contains secret material")
        self.tail = joined[-self.overlap:] if self.overlap else b""
        self.digest.update(data)
        return data


def pack_run(runs_root: Path, run_id: str, output: Path, *, include_rasters: bool = False) -> dict:
    validate_run_id(run_id)
    root = disk.child(checked_path(runs_root), run_id)
    output = checked_path(output)
    safe_leaf(output.name)
    if output.is_relative_to(checked_path(runs_root)):
        raise ValueError("archive output must be outside the runs input tree")
    if output.exists():
        raise ValueError("archive output already exists")
    if not root.is_dir():
        raise ValueError("run directory unavailable")
    secrets = environment_secrets()
    snapshot = inventory(root, secrets)
    entries, excluded = [], []
    output.parent.mkdir(parents=True, exist_ok=True)
    # The temporary file lives next to the output, never inside the source.
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix="runpack-", suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with tarfile.open(temporary, "w:gz", format=tarfile.PAX_FORMAT) as archive:
            def add(name, data):
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), 0o600, 0
                archive.addfile(info, io.BytesIO(data))

            for name, identity in snapshot.items():
                if name == "." or stat.S_ISDIR(identity[2]):
                    continue
                file = root.joinpath(*Path(name).parts)
                include, reason = selected(name, include_rasters)
                if not include:
                    excluded.append({"path": name, "reason": reason})
                    continue
                # VRT is a file containing external references, not a portable
                # raster. Never dereference it or publish local path pointers.
                if file.suffix.lower() == ".vrt":
                    raise ValueError("VRT external references cannot be exported")
                if file.suffix.lower() in TEXT and identity[4] > MAX_TEXT_BYTES:
                    raise ValueError("run text exceeds export limit")
                if file.suffix.lower() in TEXT:
                    payload = _read(file, identity)
                    source_sha = hashlib.sha256(payload).hexdigest()
                    if file.name == "session.json":
                        session = json.loads(payload)
                        if session.get("run_id") != run_id or session.get("state") not in {"closed", "aborted", "expired", "infra_aborted"}:
                            raise ValueError("pack requires terminal sessions of this run")
                    data = export_text(payload, secrets)
                    add(run_id + "/" + name, data)
                    entries.append({"path": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                                    "source_sha256": source_sha, "sanitized": data != payload})
                else:
                    if fingerprint(file) != identity:
                        raise ValueError("source changed before streaming")
                    with file.open("rb") as stream:
                        reader = _ScanningReader(stream, secrets)
                        info = tarfile.TarInfo(run_id + "/" + name)
                        info.size, info.mode, info.mtime = identity[4], 0o600, 0
                        archive.addfile(info, reader)
                    if fingerprint(file) != identity:
                        raise ValueError("source changed while streaming")
                    digest = reader.digest.hexdigest()
                    entries.append({"path": name, "size_bytes": identity[4], "sha256": digest,
                                    "source_sha256": digest, "sanitized": False})
            if not entries:
                raise ValueError("run has no exportable records")
            manifest = {"format": "ddagent-runpack-v1", "at": utc_now_iso(), "run_id": run_id,
                        "include_rasters": include_rasters, "files": entries, "excluded": excluded,
                        "text_policy": "session capabilities hashed; URL queries removed; credentials refused"}
            from ddagent.data.io import json_bytes
            add(run_id + "/MANIFEST.json", json_bytes(manifest))
        # Restat AND rehash the source after compression. Source bytes are not
        # trusted just because their timestamps still match the initial scan.
        if snapshot != inventory(root, secrets):
            raise ValueError("run tree changed while packing")
        for entry in entries:
            file = root.joinpath(*Path(entry["path"]).parts)
            if fingerprint(file) != snapshot[entry["path"]] or sha256_file_uncached(file) != entry["source_sha256"]:
                raise ValueError("source content changed while packing")
        checked_path(output)
        if output.exists():
            raise ValueError("archive output appeared while packing")
        # Publish without replacing any existing user file. Hardlink creation
        # is atomic and fails if another pack won the output name race.
        os.link(temporary, output)
        return manifest
    finally:
        temporary.unlink(missing_ok=True)
