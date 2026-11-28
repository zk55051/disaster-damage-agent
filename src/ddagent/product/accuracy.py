"""Only the published aggregate for the matching product weight may be displayed."""

import json
from pathlib import Path

from ddagent.hashing import sha256_bytes

EXPECTED_SUMMARY_SHA256 = "b3913ba32a4c5529c3fe125c4e691ebbb24e3fad3ed986184e00f5135e5ffede"
SUMMARY = Path(__file__).parent / "assets" / "xbd_seg_accuracy.json"


def verified_accuracy(report: dict) -> dict | None:
    try:
        payload = SUMMARY.read_bytes()
        digest = sha256_bytes(payload)
        if digest != EXPECTED_SUMMARY_SHA256:
            return None
        value = json.loads(payload)
        if report["weight_sha256"] != value["weight_sha256"] or report["dora_commit"] != value["dora_commit"]:
            return None
        low, high = value["primary_intervals"]["M2"]["ci95"]
        return {
            "sha256": digest,
            "tiles": value["tiles"],
            "eligible": value["eligible"],
            "events": value["events"],
            "f1": value["points"]["M2"],
            "low": low,
            "high": high,
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None
