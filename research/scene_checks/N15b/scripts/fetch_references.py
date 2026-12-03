"""Receive the six expressly scoped DORA v1.1 inputs and verify release identity."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from huggingface_hub import get_token

BASE = "https://huggingface.co/datasets/Kingdrone-Junjue/DORA/resolve/v1.1/"
RAW = Path("D:/dda/n15/n15b/raw")
HERE = Path(__file__).resolve().parents[1]
RECEIPT = HERE / "B/reference_manifest.json"
SOURCES = {
    f"images/landslide4sense/Japan_Region{region}_{band}.tif": size
    for region, sizes in ((1, (972120, 81392, 81392)), (2, (4514022, 376662, 376662)))
    for band, size in zip(("sentinel", "slope", "dem"), sizes, strict=True)
}


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def save(doc):
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    stage = RECEIPT.with_suffix(".json.tmp")
    stage.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    stage.replace(RECEIPT)


def run():
    logging.disable(logging.CRITICAL)
    record = {"started_utc": now(), "release": "v1.1", "manifest_source": BASE + "manifest.json",
              "authority": "按 N15b 冻结协议执行", "files": [], "downloaded_image_bytes": 0,
              "manifest_download_bytes": 0}
    step = "existing_huggingface_credential"
    try:
        token = get_token()
        if not token:
            record["status"] = "existing_credential_unavailable"
            return 2
        with requests.Session() as client:
            # requests strips the Authorization header on cross-host redirects.
            client.headers["Authorization"] = "Bearer " + token
            step = "read_release_manifest"
            with client.get(record["manifest_source"], timeout=(15, 45)) as response:
                response.raise_for_status()
                raw = response.content
                record["manifest_download_bytes"] = len(raw)
                record["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
                entries = json.loads(raw)["files"]
            for path, size in SOURCES.items():
                identity = entries[path]
                if identity.get("size", identity.get("bytes")) != size or len(identity["sha256"]) != 64:
                    raise ValueError("official item differs from frozen manifest identity")
                name = RAW / path
                name.parent.mkdir(parents=True, exist_ok=True)
                url = BASE + path
                step = "verify_" + name.name
                if name.exists():
                    data = name.read_bytes()
                    retrieved = False
                else:
                    step = "download_" + name.name
                    with client.get(url, timeout=(15, 90), stream=True) as response:
                        response.raise_for_status()
                        with response.raw as wire:
                            data = wire.read(size + 1, decode_content=True)
                    record["downloaded_image_bytes"] += len(data)
                    retrieved = True
                digest = hashlib.sha256(data).hexdigest()
                if len(data) != size or digest != identity["sha256"]:
                    raise ValueError("release verification failed")
                if retrieved:
                    partial = name.with_suffix(".tif.part")
                    partial.write_bytes(data)
                    partial.replace(name)
                with name.open("rb") as file:
                    if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                        raise ValueError("persisted file differs")
                record["files"].append({"product_id": path, "source_url": url, "path": str(name),
                    "expected_bytes": size, "bytes": name.stat().st_size,
                    "expected_sha256": identity["sha256"], "sha256": digest, "matches_release_manifest": True,
                    "verified_utc": now(), "acquired_utc": None,
                    "acquisition_note": "Sensing datetime not supplied in the release manifest.",
                    "downloaded_this_run": retrieved})
                save(record)
        record["status"] = "verified"
        return 0
    except (requests.RequestException, OSError, ValueError, KeyError) as error:
        response = getattr(error, "response", None)
        http_status = getattr(response, "status_code", None)
        record.update(status="existing_credential_unavailable" if http_status in (401, 403) else "failed",
                      failed_step=step, error_type=type(error).__name__, http_status=http_status)
        return 1
    finally:
        record["ended_utc"] = now()
        save(record)
        print(record["status"], "verified_files", len(record["files"]), "step", step)


if __name__ == "__main__":
    sys.exit(run())
