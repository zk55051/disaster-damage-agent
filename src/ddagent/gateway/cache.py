"""Perception-only, content-addressed cache with atomic, immutable publication."""

import copy
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ddagent.config import PathsConfig
from ddagent.contracts.loader import Contracts
from ddagent.data.io import contained_path, read_json
from ddagent.data.roots import MARKER, verify_public_root
from ddagent.dora_bridge.patch_status import patch_status
from ddagent.dora_bridge.paths import unaliased_child
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.ledger import store as disk
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.tool_contracts import StaticTool
from ddagent.timeutil import utc_now_iso


def fresh_sha(path: Path) -> str:
    # Cache integrity must not trust the process-local stat-keyed hashing cache.
    return sha256_file_uncached(path)


def metadata(artifact: Artifact) -> dict:
    return {k: getattr(artifact, k) for k in ("kind", "format", "shape", "dtype", "value_set",
        "class_schema", "file_georeferenced", "feature_count", "valid_empty")}


@dataclass
class CacheHit:
    raw: dict
    hashes: dict[str, str]
    metadata: dict[str, dict]
    directory: Path


class PerceptionCache:
    def __init__(self, paths: PathsConfig, contracts: Contracts, *, dora_root: Path | None = None) -> None:
        self.paths, self.contracts = paths, contracts
        self.root = paths.cache_root
        self.inference_patch = patch_status(dora_root or Path.cwd() / "third_party/DORA")
        self.index: dict[str, str] = {}
        self.uncommitted: set[str] = set()

    def payload(self, name: str, resolved: dict) -> dict | None:
        tool = self.contracts.tools[name]
        if not tool.cacheable or tool.category != "perception" or not tool.checkpoint or self.inference_patch == "unknown":
            return None
        checkpoint = disk.child(self.paths.data_public, "checkpoints", tool.checkpoint)
        if not checkpoint.is_file():
            return None
        params = self.contracts.path_params(name)
        schema = {k: tool.model_dump(mode="json")[k] for k in StaticTool.model_fields}
        return {"tool": name, "dora_commit": self.contracts.dora_commit,
                "tool_schema_sha256": sha256_text(canonical_json(schema)),
                "checkpoint_sha256": fresh_sha(checkpoint), "inference_patch": self.inference_patch,
                "input_sha256": [fresh_sha(Path(resolved[p])) for p in sorted(params)],
                "args": {p: v for p, v in resolved.items() if p not in params}}

    def key(self, name: str, resolved: dict) -> str | None:
        payload = self.payload(name, resolved)
        return sha256_text(canonical_json(payload)) if payload is not None else None

    def _receipt(self, key: str, payload: dict | None = None) -> tuple[dict, str]:
        directory = disk.child(self.root, key)
        path = disk.child(directory, "receipt.json")
        digest = fresh_sha(path)
        if key in self.index and digest != self.index[key]:
            raise ValueError("cache receipt changed after indexing")
        receipt = read_json(path)
        if (not isinstance(receipt, dict) or set(receipt) != {"version", "key", "key_payload", "raw", "files", "publication_id"}
                or type(receipt["version"]) is not int or receipt["version"] != 1
                or not all(isinstance(receipt[k], dict) for k in ("key_payload", "raw", "files"))
                or receipt["key"] != key or sha256_text(canonical_json(receipt["key_payload"])) != key
                or (payload is not None and receipt["key_payload"] != payload)):
            raise ValueError("cache key payload mismatch")
        publication_id = receipt["publication_id"]
        if not isinstance(publication_id, str) or not publication_id.startswith("_pending-"):
            raise ValueError("invalid cache publication identity")
        disk.child(self.root, publication_id)
        name = receipt["key_payload"]["tool"]
        tool = self.contracts.tools[name]
        if not tool.cacheable or tool.category != "perception" or receipt["raw"].get("tool") != name:
            raise ValueError("invalid cached tool")
        if set(receipt["files"]) != set(tool.outputs):
            raise ValueError("cache output keys mismatch")
        filenames = []
        for output, item in receipt["files"].items():
            if (not isinstance(item, dict) or set(item) != {"filename", "sha256", "size_bytes", "metadata"}
                    or not isinstance(item["metadata"], dict) or not isinstance(item["sha256"], str)
                    or type(item["size_bytes"]) is not int or item["size_bytes"] <= 0):
                raise ValueError("invalid cache file receipt")
            filename = item["filename"]
            file = disk.child(directory, filename)
            filenames.append(filename)
            if (filename == "receipt.json" or receipt["raw"].get(output) != filename or
                    not re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) or
                    not file.is_file() or file.stat().st_size != item["size_bytes"] or
                    fresh_sha(file) != item["sha256"]):
                raise ValueError("cache file receipt mismatch")
            if item["metadata"].get("kind") != tool.outputs[output].kind:
                raise ValueError("cache metadata kind mismatch")
        if len(set(filenames)) != len(filenames) or set(p.name for p in directory.iterdir()) != {*filenames, "receipt.json"}:
            raise ValueError("unexpected cache files")
        return receipt, digest

    def _quarantine(self, directory: Path, reason: str) -> None:
        quarantine = disk.child(self.root, "_quarantine")
        quarantine.mkdir(exist_ok=True)
        number = 0
        target = disk.child(quarantine, directory.name + f"-{number}")
        while target.exists():
            number += 1
            target = disk.child(quarantine, directory.name + f"-{number}")
        disk.append_jsonl(disk.child(quarantine, "events.jsonl"),
                          {"at": utc_now_iso(), "entry": directory.name, "reason": reason})
        disk.replace(directory, target)

    def load_index(self) -> dict[str, str]:
        self.index.clear()
        if not self.root.exists():
            return {}
        for entry in sorted(self.root.iterdir()):
            if entry.name == "_quarantine":
                disk.child(self.root, entry.name)
                continue
            try:
                checked = disk.child(self.root, entry.name)
                if not re.fullmatch(r"[0-9a-f]{64}", entry.name):
                    raise ValueError("unpublished cache directory")
                _, digest = self._receipt(entry.name)
                self.index[entry.name] = digest
            except (OSError, ValueError, TypeError, KeyError):
                # Invalid aliases are refused, never moved through a link.
                try:
                    checked = disk.child(self.root, entry.name)
                    self._quarantine(checked, "invalid_or_unpublished_cache")
                except (OSError, ValueError):
                    continue  # Remains unindexed; lookup still rejects it.
        return dict(self.index)

    def materialize(self, key: str, payload: dict, directory: Path, call_id: str) -> CacheHit | None:
        entry = disk.child(self.root, key)
        if not entry.exists():
            return None
        if key in self.uncommitted:
            raise ValueError("cache publication has not committed")
        receipt, digest = self._receipt(key, payload)
        destination = disk.child(directory, "artifacts", "_cache-" + call_id)
        destination.parent.mkdir(exist_ok=True)
        destination.mkdir()
        try:
            raw, hashes, meta = copy.deepcopy(receipt["raw"]), {}, {}
            for output, item in receipt["files"].items():
                source = disk.child(entry, item["filename"])
                target = disk.child(destination, item["filename"])
                try:
                    os.link(source, target)
                except OSError:
                    shutil.copyfile(source, target)
                raw[output] = str(target)
                hashes[output], meta[output] = item["sha256"], item["metadata"]
            self.index[key] = digest
            return CacheHit(raw, hashes, meta, destination)
        except BaseException:
            self.cleanup(destination)
            raise

    def verify_warm_summary(self, summary: dict) -> bool:
        """Recheck R-gold cache bytes/identity for T15 without importing gold.

        The caller must separately match summary.identity to its intended split.
        """
        if (not summary.get("warm_cache_complete") or not summary.get("completed") or
                summary.get("n_succeeded") != summary.get("n_tasks") or not summary.get("n_tasks") or
                summary.get("cache_root_identity") != sha256_text(str(self.root)) or
                summary.get("cache_verified_calls") != summary.get("perception_calls") or
                not summary.get("perception_calls") or not summary.get("cache_receipt_sha256")):
            return False
        try:
            marker = unaliased_child(self.paths.data_public, MARKER)
            if fresh_sha(marker) != summary.get("data_public_manifest_sha256"):
                return False
            verify_public_root(self.paths.data_public)
            # Re-read bytes, including same-size/same-mtime changes, rather than
            # treating a marker or a process-local stat hash cache as proof.
            for item in read_json(marker)["manifest"]:
                resource = contained_path(self.paths.data_public, item["path"])
                if fresh_sha(resource) != item["sha256"]:
                    return False
            for key, expected in summary["cache_receipt_sha256"].items():
                receipt, digest = self._receipt(key)
                payload = receipt["key_payload"]
                tool = self.contracts.tools[payload["tool"]]
                schema = {k: tool.model_dump(mode="json")[k] for k in StaticTool.model_fields}
                if (digest != expected or payload["dora_commit"] != self.contracts.dora_commit or
                        payload["inference_patch"] != self.inference_patch or
                        payload["tool_schema_sha256"] != sha256_text(canonical_json(schema)) or
                        payload["checkpoint_sha256"] != fresh_sha(disk.child(self.paths.data_public, "checkpoints", tool.checkpoint))):
                    return False
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return True

    def prepare(self, key: str, payload: dict, raw: dict, artifacts: list[Artifact]) -> Path | None:
        self.root.mkdir(parents=True, exist_ok=True)
        if disk.child(self.root, key).exists():
            self._receipt(key, payload)
            return None  # Existing entries are immutable.
        staging = Path(tempfile.mkdtemp(prefix="_pending-", dir=self.root))
        try:
            files = {}
            cached_raw = {"tool": payload["tool"], "classes": copy.deepcopy(raw["classes"])}
            for artifact in artifacts:
                filename = Path(artifact.path).name
                target = disk.child(staging, filename)
                # Copy when publishing: session writes must not mutate the cache.
                shutil.copyfile(artifact.path, target)
                digest = fresh_sha(target)
                if digest != artifact.sha256:
                    raise ValueError("artifact changed during cache write")
                files[artifact.output_key] = {"filename": filename, "sha256": digest,
                    "size_bytes": target.stat().st_size, "metadata": metadata(artifact)}
                cached_raw[artifact.output_key] = filename
            disk.write_json(disk.child(staging, "receipt.json"), {"version": 1, "key": key,
                "key_payload": payload, "raw": cached_raw, "files": files, "publication_id": staging.name})
            return staging
        except BaseException:
            self.cleanup(staging)
            raise

    def publish(self, staging: Path | None, key: str) -> bool:
        if staging is None:
            return False
        target = disk.child(self.root, key)
        if target.exists():
            self.cleanup(staging)
            self._receipt(key)
            return False
        try:
            disk.replace(staging, target)
            self.index[key] = fresh_sha(disk.child(target, "receipt.json"))
        except BaseException:
            # We own this new directory; a post-rename failure must not leave
            # a success entry after the executor rolls its call back.
            if not staging.exists():
                self.cleanup(target)
            raise
        return True

    def remove(self, key: str) -> None:
        self.cleanup(disk.child(self.root, key))
        self.index.pop(key, None)

    @staticmethod
    def cleanup(directory: Path) -> None:
        if not directory.exists():
            return
        for item in directory.iterdir():
            checked = disk.child(directory, item.name)
            if not checked.is_file():
                raise ValueError("unexpected cache staging content")
            checked.unlink()
        directory.rmdir()
