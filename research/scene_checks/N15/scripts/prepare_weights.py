"""Fetch precisely two frozen DORA checkpoints and verify the release manifest."""
import hashlib
import json
import logging
import os
import sys
from pathlib import Path

ROOT = Path("D:/dda/n15")
EVIDENCE = Path(__file__).resolve().parents[1] / "weight_receipt.json"
REPO = "Kingdrone-Junjue/DORA"
ENDPOINT = "https://huggingface.co"
SIZES = {
    "seg_landslide_ms.safetensors": 14_950_656,
    "seg_landslide_bitemporal.safetensors": 152_728_920,
}


def save(receipt):
    stage = EVIDENCE.with_suffix(".tmp")
    stage.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    stage.replace(EVIDENCE)


def main():
    os.environ.update(HF_ENDPOINT=ENDPOINT, HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_XET="1",
                      HF_HUB_DISABLE_PROGRESS_BARS="1", HF_DEBUG="0", HF_HUB_VERBOSITY="error")
    logging.disable(logging.CRITICAL)
    from huggingface_hub import get_token, hf_hub_download, hf_hub_url
    import requests

    receipt = {"release": "v1.1", "status": "started", "files": []}
    step = "cached_credential"
    try:
        token = get_token()
        if not token:
            receipt.update(status="needs_manual_download", step=step)
            return 2
        def url(path):
            return hf_hub_url(REPO, path, repo_type="dataset", revision="v1.1", endpoint=ENDPOINT)
        step = "read_official_manifest_metadata"
        response = requests.get(url("manifest.json"), headers={"Authorization": "Bearer " + token}, timeout=(10, 35))
        response.raise_for_status()
        metadata = response.json()["files"]
        for name, size in SIZES.items():
            relative = "checkpoints/" + name
            expected = metadata[relative]
            step = "verify_release_identity"
            expected_size = expected.get("size", expected.get("bytes"))
            expected_hash = expected["sha256"]
            if expected_size != size or len(expected_hash) != 64:
                raise ValueError("manifest mismatch")
            file = ROOT / relative
            step = "download_" + name
            if not file.exists():
                hf_hub_download(REPO, relative, repo_type="dataset", revision="v1.1", endpoint=ENDPOINT,
                                local_dir=ROOT, token=token, etag_timeout=25)
            step = "verify_local_bytes"
            with file.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if file.stat().st_size != size or digest != expected_hash:
                raise ValueError("local bytes mismatch")
            receipt["files"].append({"product_id": relative, "source_url": url(relative), "path": str(file),
                                     "acquired_utc": None, "acquisition_note": "model weight, no sensing date",
                                     "bytes": size, "sha256": digest, "matches_release_manifest": True})
            save(receipt)
        receipt["status"] = "verified"
        return 0
    except Exception as error:
        http_status = getattr(getattr(error, "response", None), "status_code", None)
        receipt.update(status="needs_manual_download" if http_status in (401, 403) else "incomplete",
                       step=step, error_type=type(error).__name__, http_status=http_status)
        return 1
    finally:
        save(receipt)
        print(json.dumps(receipt, ensure_ascii=True))


if __name__ == "__main__":
    sys.exit(main())
