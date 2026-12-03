"""Fetch only the public GVLM v1.1 release ZIP and hash its exact bytes."""
import hashlib
import json
import time
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
from zipfile import ZipFile

import requests


FILE_ID = "1DzeMZQuTVC5xJF00B0i1Jv8xXYXwIX7P"
PAGE = f"https://drive.google.com/file/d/{FILE_ID}/view"
EXPECTED_BYTES = 1_518_726_780
RAW = Path("D:/dda/n15/raw/gvlm_v1_1")
EVIDENCE = Path(__file__).resolve().parents[1] / "D"
NAME = "GVLM_1.1_8bit.zip"


class Form(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.fields = {}
        self.active = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("id") == "download-form":
            self.action = attrs.get("action")
            self.active = True
        if self.active and tag == "input" and attrs.get("type") == "hidden":
            self.fields[attrs["name"]] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self.active = False


def fetch(part):
    initial = part.stat().st_size if part.exists() else 0
    params = {"id": FILE_ID, "export": "download"}
    endpoint = "https://drive.usercontent.google.com/download"
    with requests.Session() as session:
        with session.get(endpoint, params=params, stream=True, timeout=30) as conf:
            if conf.status_code != 200 or "text/html" not in conf.headers.get("Content-Type", ""):
                raise ValueError(f"Unsupported confirmation response HTTP {conf.status_code}")
            form = Form()
            form.feed(conf.text)
        if not form.action or urlparse(form.action).hostname != "drive.usercontent.google.com":
            raise ValueError("Missing publisher download confirmation")
        hdr = {"Range": f"bytes={initial}-"}
        with session.get(form.action, params=form.fields, headers=hdr, stream=True, timeout=(30, 80)) as resp:
            expected_range = f"bytes {initial}-{EXPECTED_BYTES - 1}/{EXPECTED_BYTES}"
            if not ((resp.status_code == 206 and resp.headers.get("Content-Range") == expected_range)
                    or (resp.status_code == 200 and not initial)):
                raise ValueError(f"Invalid archive range. HTTP {resp.status_code}")
            if (NAME not in resp.headers.get("Content-Disposition","")
                    or resp.headers.get("Content-Type","").split(";")[0] not in {"application/zip","application/octet-stream"}):
                raise ValueError("Archive identity check failed")
            size = initial
            last = time.monotonic()
            with part.open("ab" if initial else "xb") as dest:
                for chunk in resp.iter_content(2**20):
                    size += len(chunk)
                    if size > EXPECTED_BYTES:
                        raise ValueError("Archive larger than declared")
                    dest.write(chunk)
                    if time.monotonic() - last > 20:
                        print("received_bytes", size, flush=True)
                        last = time.monotonic()


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    target = RAW / NAME
    part = RAW / (NAME + ".part")
    if not target.exists():
        if not part.exists() or part.stat().st_size < EXPECTED_BYTES:
            fetch(part)
        if part.stat().st_size != EXPECTED_BYTES:
            raise ValueError("Incomplete ZIP")
        with ZipFile(part) as zf:
            print("ZIP_entries", len(zf.infolist()), flush=True)
        part.rename(target)
    if target.stat().st_size != EXPECTED_BYTES:
        raise ValueError("Existing archive size differs from publisher")
    with target.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    proof = {
        "source_url": PAGE, "product_id": NAME, "publisher_file_id": FILE_ID,
        "path": str(target), "bytes": target.stat().st_size, "sha256": digest,
        "acquired_utc": None, "acquired_utc_note": "Archive bundles multiple events and image acquisitions.",
        "verified_at_utc": datetime.now(UTC).isoformat(), "publisher_sha256": None,
    }
    (EVIDENCE / "archive.json").write_text(json.dumps(proof, indent=2)+"\n", encoding="utf-8", newline="\n")
    print(json.dumps(proof), flush=True)


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as exc:
        raise SystemExit("Anonymous GVLM endpoint: " + type(exc).__name__) from None
