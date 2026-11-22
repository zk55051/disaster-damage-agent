"""Offline copies from DORA v1.1 (Apache-2.0).

Source commit 0463254facde24302fa4fef360975f6d1f195eee,
dora/evaluation.py: L26–27 (tolerances), L47–68 (normalizers),
L663–686 (_flatten_trajectory). Logic unchanged; type syntax modernized.
The official flattening only removes wrappers, never expands args.calls.
Full Apache-2.0 license: licenses/DORA-Apache-2.0.txt. Upstream copyright
and attribution are retained in third_party/DORA at the pinned commit.
"""

import re
import unicodedata
from typing import Any

TAU_R = 0.2
TAU_A = 1.0

# Literal missing-input envelopes, pinned dora/tools/analysis.py L167,
# L1605, L1919 (0463254, Apache-2.0). These are not valid empty inputs.
MISSING_INPUT_NOTES = ("No input data available; returning empty result",
                       "No raster data available", "No input vector available")


def normalize_string(s: Any) -> str:
    if not isinstance(s, str):
        s = str(s)
    s = unicodedata.normalize("NFKC", s)
    s = s.lower().strip()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_tool_name(name: str | None) -> str:
    if not name:
        return ""
    name = name.split("(")[0].strip()
    if "." not in name and "_" in name:
        parts = name.split("_", 1)
        return f"{parts[0]}.{parts[1]}"
    return name


def _flatten_trajectory(traj: list[dict]) -> list[dict]:
    flat = []
    for step in traj:
        if not isinstance(step, dict):
            continue
        call = step.get("call", "")
        normalized = normalize_tool_name(call)
        if normalized in ("tool.loop", "tool.reduce"):
            continue
        elif call:
            flat.append(step)
    return flat
