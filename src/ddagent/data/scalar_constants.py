"""Deterministic public-text scalar extraction; never read gold or infer units.

The English forms are the explicit templates reviewed in N05 C4. Chinese
forms accept only the same literal roles with Arabic decimals and metre units.
This is a restricted preparation operation, never a runtime numeric guesser.
"""

import json
import math
import re
from pathlib import Path
from typing import Any

from ddagent.data.io import json_bytes, publish_files, safe_relative
from ddagent.dora_bridge.paths import unaliased_child
from ddagent.hashing import canonical_json, sha256_bytes, sha256_file_uncached, sha256_text
from ddagent.schemas.public_task import PublicTask

EXTRACTOR_VERSION = "public_scalars_v1"
NUMBER = r"(?P<value>[0-9]+(?:\.[0-9]+)?)"
GRAMMAR = {
    "version": EXTRACTOR_VERSION,
    "depth_m": [
        rf"\b(?:average\s+)?debris\s+(?:pile\s+)?(?:height|depth)\s+of\s+{NUMBER}\s*(?P<unit>meters?)\b",
        rf"(?<![\w.,+\-]){NUMBER}\s*(?P<unit>m)\s+debris\s+depth\b",
        rf"\bassuming\s+{NUMBER}\s*(?P<unit>meters?)\s+average\s+depth\b",
        rf"\buniform\s+{NUMBER}\s*(?P<unit>m)\s+depth\b",
        rf"(?:平均)?(?:碎屑|废墟|瓦砾)(?:堆积|堆)?(?:高度|深度)(?:为|是)?\s*{NUMBER}\s*(?P<unit>米)",
    ],
    "capacity_m3": [
        rf"\btruck\s+capacity\s+of\s+{NUMBER}\s*(?P<unit>cubic\s+meters?)\b",
        rf"(?<![\w.,+\-]){NUMBER}\s*(?P<unit>m\^3|m³|-cubic-meter)\s+(?:dump\s+)?truck(?:s|\s+loads|\s+trips)?\b",
        rf"\btrucks\s+of\s+{NUMBER}\s*(?P<unit>m\^3|m³)\s+capacity\b",
        rf"(?:卡车|货车)(?:容量|容积)(?:为|是)?\s*{NUMBER}\s*(?P<unit>立方米)",
    ],
    "unsupported_prefix": r"(?:\b(?:about|approximately|approx\.?|roughly|around|at\s+(?:most|least)|up\s+to|(?:no\s+)?(?:less|more)\s+than|no|not|without|maximum|minimum)|约|大约|不超过|至少|[<>≤≥~≈])\s*$",
    "unsupported_range_prefix": r"(?:\bbetween\s+[0-9]+(?:\.[0-9]+)?(?:\s*(?:m(?:\^3|³)?|meters?|cubic\s+meters?)\b)?\s+and|\b[0-9]+(?:\.[0-9]+)?(?:\s*(?:m(?:\^3|³)?|meters?|cubic\s+meters?)\b)?\s*(?:to\b|[-–—~]))\s*$",
    "unsupported_suffix": r"^\s*(?:/|每|per\b|squared\b|cubed\b|square\b|cubic\b|[²³0-9^_±]|\+/?-|(?:to|or)\s+[0-9]|(?:about|approximately|approx\.?|roughly|around|at\s+(?:most|least)|or\s+(?:less|more)|not|(?:is|was|are|were)\s+not)\b|左右|上下|以下|以上|以内|以外)",
    "number_policy": "positive finite ASCII decimal; no sign, exponent, grouping, inference or unit conversion",
    "ambiguity_policy": "different values for one role fail; repeated equal mentions retain every source span",
}
ROLE_NAMES = {"depth_m": "depth", "capacity_m3": "capacity"}


def extract_scalar_constants(question: str) -> list[dict[str, Any]]:
    """Return explicit depth/capacity source spans, or fail on role ambiguity."""
    if not isinstance(question, str):
        raise TypeError("question must be text")
    question_sha256 = sha256_text(question)
    found = {}
    for role in ROLE_NAMES:
        for pattern in GRAMMAR[role]:
            for match in re.finditer(pattern, question, re.IGNORECASE):
                if (re.search(GRAMMAR["unsupported_prefix"], question[:match.start()], re.IGNORECASE)
                        or re.search(GRAMMAR["unsupported_range_prefix"], question[:match.start()], re.IGNORECASE)
                        or re.search(GRAMMAR["unsupported_suffix"], question[match.end():], re.IGNORECASE)):
                    continue
                value = float(match["value"])
                if not math.isfinite(value) or value <= 0:
                    raise ValueError("explicit scalar must be positive and finite")
                row = {"name": ROLE_NAMES[role], "role": role, "value": value, "unit": match["unit"],
                       "excerpt": match[0], "span": [match.start(), match.end()],
                       "question_sha256": question_sha256}
                found[(role, match.start(), match.end())] = row
    result = sorted(found.values(), key=lambda row: (*row["span"], row["role"]))
    for role in ROLE_NAMES:
        if len({row["value"] for row in result if row["role"] == role}) > 1:
            raise ValueError("ambiguous explicit scalar role; review required")
    return result


def _plain_path(path: Path) -> Path:
    """Check each ancestor before reads/enumeration/writes, including junctions."""
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        # Validate a component before any later '..' can leave it; resolving
        # the whole path first would hide an alias followed by '..'.
        current = current.parent if part == ".." else unaliased_child(current, part)
    return current


def _read_document(path: Path) -> tuple[Any, str]:
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("nonfinite JSON value")

    content = path.read_bytes()
    return json.loads(content, object_pairs_hook=pairs, parse_constant=invalid_constant), sha256_bytes(content)


def prepare_scalar_overlay(public_root: Path, split: str, task_ids: list[str]) -> dict[str, Any]:
    """Read only one exact public split; emit no question text to stdout/logs."""
    if split not in {"dev", "test"} or not task_ids or len(set(task_ids)) != len(task_ids):
        raise ValueError("invalid extraction scope")
    root = _plain_path(public_root)
    directory = _plain_path(root / split)
    if not directory.is_dir():
        raise ValueError("public extraction split is unavailable")
    names = set()
    for task_id in task_ids:
        name = safe_relative(task_id + ".json")
        if len(name.parts) != 1:
            raise ValueError("unsafe extraction task identity")
        names.add(name.name)
    # Validate every leaf before reading any document; never recurse.
    files = [_plain_path(path) for path in directory.iterdir()]
    if {path.name for path in files} != names or any(not path.is_file() for path in files):
        raise ValueError("public extraction files differ from the fixed task scope")
    entries = {}
    for path in sorted(files):
        raw, digest = _read_document(path)
        task = PublicTask.model_validate(raw)
        if task.split != split or path.name != task.task_id + ".json":
            raise ValueError("public extraction task identity differs from scope")
        rows = extract_scalar_constants(task.question)
        constants, sources = {}, {}
        for row in rows:
            constants[row["name"]] = {"role": row["role"], "value": row["value"]}
            sources.setdefault(row["name"], []).append(row)
        entries[task.task_id] = {"source_manifest_sha256": digest, "question_sha256": sha256_text(task.question),
                                 "scalar_constants": constants, "evidence": sources}
    return {"version": 1, "extractor_version": EXTRACTOR_VERSION,
            "grammar_sha256": sha256_text(canonical_json(GRAMMAR)),
            "extractor_sha256": sha256_file_uncached(Path(__file__)), "split": split, "entries": entries,
            "summary": {"tasks": len(entries), "tasks_with_constants": sum(bool(x["scalar_constants"]) for x in entries.values()),
                        "constants": sum(len(x["scalar_constants"]) for x in entries.values()),
                        "empty_tasks": sum(not x["scalar_constants"] for x in entries.values())}}


def write_scalar_overlay(document: dict[str, Any], output: Path, protected: list[Path]) -> str:
    """Publish a new sidecar only; never overwrite source or frozen records."""
    target = _plain_path(output)
    if target.exists() or target.suffix != ".json":
        raise ValueError("scalar output must be a new JSON sidecar")
    if any(target.is_relative_to(_plain_path(path)) for path in protected):
        raise ValueError("scalar output cannot be inside protected source or protocol roots")
    payload = json_bytes(document)
    publish_files({target: payload})
    return sha256_bytes(payload)
