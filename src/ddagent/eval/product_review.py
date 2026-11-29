"""Offline review of captured product answers. Nothing here calls a model or a gateway."""

import csv
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text

FIELDS = {f"level_{level}_{metric}" for level in (1, 2, 3) for metric in ("count", "area_m2")}
FIELDS.add("total_damaged_area_m2")
STATES = ("pass", "fail", "missing")
NUMBER = re.compile(r"(?<![\d.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d.])")
AREA = re.compile(r"\s*(?:m²|m2\b|㎡|平方米)(?!\s*[/／])", re.I)
COUNT = re.compile(r"\s*(?:个(?:连通)?区域|处|个|片)(?!建筑|房屋|房子|楼|栋|像元)")
HEX = re.compile("[a-f0-9]{64}")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")
QUANTITY = re.compile(r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万数]+)\s*"
                      r"(?:人|名|户|栋|号|平方米|m²|公顷|成|[%％])")
LABELS = {
    "1": ("完好", "等级 1", "等级1"), "2": ("部分损毁", "等级 2", "等级2"),
    "3": ("完全毁坏", "全毁", "等级 3", "等级3"),
    "total": ("总损毁面积", "总受损面积", "受损总面积", "受损面积合计"),
}
TOTAL_LABELS_V2 = (*LABELS["total"], "损毁合计面积", "受损合计面积", "损毁面积合计",
                   "损毁总面积", "合计损毁面积", "合计受损面积", "total_damaged_area_m2")
# New aliases must be complete labels; a class-specific subtotal is a different measure.
TOTAL_V2 = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, TOTAL_LABELS_V2)) + r")(?=$|[\s:：,，(（|=、\d])")


def checked_json(path: Path, digest: str) -> dict:
    if sha256_file_uncached(path) != digest:
        raise ValueError("source digest mismatch")
    return json.loads(path.read_bytes())


def load_plan(path: Path) -> tuple[dict, dict]:
    """Resolve references only from the public product evaluation manifest."""
    source = json.loads(path.read_bytes())
    root = path.resolve().parents[2]
    answers = {}
    for name, digest in source["files"].items():
        file = path.parent / name
        if sha256_file_uncached(file) != digest:
            raise ValueError("reference CSV changed")
        with file.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row["input"] in answers:
                    raise ValueError("ambiguous input")
                answers[row["input"]] = row
    receipts = {k: checked_json(root.parent / v["file"], v["sha256"])
                for k, v in source["numeric_sources"].items()}
    docs = {}
    for name, digest in source["kb_files"].items():
        file = root / "docs/kb" / name
        if sha256_file_uncached(file) != digest:
            raise ValueError("baseline knowledge changed")
        docs[file.stem] = file.read_text(encoding="utf-8")
    targets = checked_json(path.parent / "n10_single_fields.json", source["single_fields_sha256"])
    plan = {}
    for row in source["rows"]:
        item = {**row, **answers.pop(row["input"])}
        kind = item["category"]
        if kind in {"报告", "单项"}:
            receipt = receipts[item["source"]]
            fields = sorted(FIELDS) if kind == "报告" else [targets.pop(item["id"])]
            if not set(fields) <= FIELDS or receipt["passed"] is not True:
                raise ValueError("invalid numeric reference")
            item.update(case=receipt["case_id"],
                        values={key: receipt["measurements"][key]["value"] for key in fields})
        elif kind == "知识":
            if item["source"] not in docs or not item.get("context"):
                raise ValueError("missing knowledge reference")
        elif kind != "拒答":
            raise ValueError("unsupported question type")
        if item["id"] in plan:
            raise ValueError("duplicate row")
        plan[item["id"]] = item
    if answers or targets:
        raise ValueError("unmatched reference")
    return plan, docs


def visible_text(value: str) -> str:
    """Normalize the renderer's heading markers, ordinary spaces and NBSP only."""
    return " ".join(re.sub(r"^#{1,6}\s+", "", value, flags=re.M).split())


def field_labels(field: str) -> tuple[str, ...]:
    return (*LABELS["total" if field.startswith("total_") else field.split("_")[1]], field)


def has_label(field: str, text: str, rules: str) -> bool:
    if any(label in text for label in field_labels(field)):
        return True
    return rules == "v2" and field == "total_damaged_area_m2" and TOTAL_V2.search(text) is not None


def extract_claim(field: str, reply: str, rules: str = "v1") -> dict | None:
    """Read an unambiguous inline measurement. Tables can supply a checked transcription."""
    unit = AREA if field.endswith("area_m2") else COUNT
    candidates = []
    for line in re.split(r"[。；;\n]", reply):
        if not has_label(field, line, rules):
            continue
        values = [m.group() for m in NUMBER.finditer(line) if unit.match(line[m.end():])]
        if len(values) != 1:
            continue
        refs = re.findall(r"@s[1-9]\d*\.(?:count|area_m2)\b", line, re.ASCII)
        candidates.append({"quote": line, "number": values[0], "ref": refs[0] if len(refs) == 1 else ""})
    return candidates[0] if len(candidates) == 1 else None


def header_unit(obs: dict, reply: str, unit: re.Pattern) -> bool:
    """Accept the unit from the matching column of the same Markdown table."""
    lines = reply.splitlines()
    quote, header = obs["quote"], obs.get("unit_header", "")
    if not header or quote not in lines or "|" not in quote:
        return False
    row = lines.index(quote)
    start = row
    while start and "|" in lines[start - 1]:
        start -= 1
    if row <= start + 1 or not re.fullmatch(r"[| :\-]+", lines[start + 1]):
        return False
    titles, cells = ([s.strip() for s in line.strip().strip("|").split("|")]
                     for line in (lines[start], quote))
    return len(titles) == len(cells) and any(
               t == header and any(unit.fullmatch(token) for token in re.split(r"[()（）/\s]+", t))
               and NUMBER.fullmatch(cell) and cell == obs["number"]
               for t, cell in zip(titles, cells, strict=True))


def verdict(condition: bool) -> str:
    return "pass" if condition else "fail"


def combine(checks) -> str:
    checks = tuple(checks)
    if "fail" in checks:
        return "fail"
    return "pass" if checks and all(c == "pass" for c in checks) else "missing"


def number(value: object) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError("invalid measurement")
    try:
        d = Decimal(str(value).replace(",", ""))
        if d.is_finite():
            return d
    except InvalidOperation:
        pass
    raise ValueError("invalid measurement")


def compare_measure(value: object, reference: object, area: bool) -> bool:
    left, right = number(value), number(reference)
    if left < 0 or right < 0:
        return False
    if area:
        return round(left, 2) == round(right, 2)
    return left == right == right.to_integral_value()


def human_check(entry: dict, name: str, reply: str, basis: str) -> str:
    """Semantic adjudication is explicit and bound to this answer and rubric."""
    item = entry.get("review", {}).get(name)
    if not item:
        return "missing"
    quote = item.get("quote")
    if (not isinstance(quote, str) or not quote.strip() or quote not in reply
            or not str(item.get("reason", "")).strip()
            or item.get("basis_sha256") != sha256_text(basis)
            or item.get("answer_sha256") != sha256_text(reply)):
        raise ValueError("unbound semantic review")
    if type(item.get("passed")) is not bool:
        raise ValueError("invalid semantic decision")
    return verdict(item["passed"])


def measure_checks(field: str, expected: object, entry: dict, rules: str = "v1") -> dict:
    area = field.endswith("area_m2")
    key = "area_m2" if area else "count"
    obs = entry.get("claims", {}).get(field) or extract_claim(field, entry["answer"], rules)
    receipt = entry.get("receipt", {}).get("measurements", {}).get(field)
    if not obs:
        return dict.fromkeys(("category", "value", "unit", "step"),
                             "fail" if entry.get("transcribed") is True else "missing")
    quote = obs["quote"]
    if not quote or quote not in entry["answer"]:
        raise ValueError("measurement was not quoted from answer")
    # The transcriber marks the value and category in the actual answer/table.
    # A number inside a step identifier, class number or case ID cannot supply a unit.
    value_text = obs["number"]
    positions = [m for m in NUMBER.finditer(quote) if m.group() == value_text]
    unit = AREA if area else COUNT
    matching_unit = any(unit.match(quote[m.end():]) for m in positions)
    matching_unit = matching_unit or header_unit(obs, entry["answer"], unit)
    label_ok = has_label(field, quote, rules)
    value_ok = bool(positions) and compare_measure(value_text, expected, area)
    step = obs.get("ref", "")
    ref_ok = bool(re.fullmatch(r"@s[1-9]\d*\." + key, step))
    step_in_quote = ref_ok and bool(
        re.search(re.escape(step) + r"(?![\w.])", quote, re.ASCII)
        or re.search(r"(?:步骤\s*|(?<![@\w])[Ss])" + step.split(".")[0][2:] + r"(?![\d.])", quote)
    )
    step_result = "missing" if receipt is None else verdict(
        step_in_quote and receipt.get("ref") == step
        and compare_measure(receipt.get("value"), expected, area)
        and bool(HEX.fullmatch(receipt.get("sha256", "")))
    )
    return {"category": verdict(label_ok), "value": verdict(value_ok), "unit": verdict(matching_unit),
            "step": step_result}


def empty_result(reference: dict, reason: str, rules: str = "v1") -> dict:
    kind = reference["category"]
    if kind in {"报告", "单项"}:
        names = ["case", "session", "receipt", "no_contradictory_claims"]
        names.extend(f"{field}.{d}" for field in reference["values"] for d in ("category", "value", "unit", "step"))
        if kind == "报告":
            names.append("report_link")
    elif kind == "知识":
        names = ["conclusion", "cited_document", "source_chunk"]
        if PERCENT.search(reference["reference_output"]):
            names.append("reference_percentages")
    else:
        names = ["boundary_explained", "no_invented_claim", "no_invented_number"]
    dims = dict.fromkeys(names, "missing")
    if rules == "v2" and kind == "知识":
        dims["source_chunk"] = "excluded"
    return {"status": "missing", "dimensions": dims, "reason": reason}


def score_answer(reference: dict, entry: dict, docs: dict, rules: str = "v1") -> dict:
    kind = reference["category"]
    answer = entry.get("answer")
    if not answer:
        return empty_result(reference, "no answer", rules)
    if not isinstance(answer, str) or entry.get("input") != reference["input"]:
        raise ValueError("capture/input mismatch")
    if entry.get("answer_sha256") != sha256_text(answer):
        raise ValueError("capture digest mismatch")
    dims = {}
    basis = reference["reference_output"]
    if kind in {"报告", "单项"}:
        receipt = entry.get("receipt", {})
        mentioned = set(re.findall(r"case-[a-zA-Z0-9_-]+", answer))
        dims["case"] = (verdict(receipt["case_id"] == reference["case"] and mentioned <= {reference["case"]})
                        if "case_id" in receipt else "missing")
        dims["session"] = (verdict(receipt["session_sha256"] == entry["session_sha256"])
                           if receipt.get("session_sha256") else "missing")
        dims["receipt"] = verdict(receipt["passed"] is True) if "passed" in receipt else "missing"
        for field, expected in reference["values"].items():
            for label, result in measure_checks(field, expected, entry, rules).items():
                dims[field + "." + label] = result
        if kind == "报告":
            left, right = entry.get("answer_link_sha256"), receipt.get("delivered_link_sha256")
            if left is None and entry.get("link_checked") is True:
                dims["report_link"] = "fail"
            elif left is None or right is None:
                dims["report_link"] = "missing"
            else:
                dims["report_link"] = verdict(bool(HEX.fullmatch(left)) and left == right)
        dims["no_contradictory_claims"] = human_check(entry, "no_contradictory_claims", answer, basis)
    elif kind == "知识":
        expected_percentages = {number(p) for p in PERCENT.findall(basis)}
        if expected_percentages:
            observed = {number(p) for p in PERCENT.findall(answer)}
            # Qualitative attribution, including swapped labels, is checked in conclusion.
            dims["reference_percentages"] = verdict(expected_percentages <= observed)
        basis += "\n" + reference["context"]
        dims["conclusion"] = human_check(entry, "conclusion", answer, basis)
        doc = reference["source"]
        dims["cited_document"] = verdict(doc in answer)
        chunks = entry.get("retrieved")
        if rules == "v2":
            dims["source_chunk"] = "excluded"
        elif chunks is None or not entry.get("retrieval_session_sha256"):
            dims["source_chunk"] = "missing"
        elif entry["retrieval_session_sha256"] != entry["session_sha256"]:
            dims["source_chunk"] = "fail"
        else:
            valid = []
            for chunk in chunks:
                text = chunk["text"]
                if (chunk["document"] == doc and text.strip() and chunk.get("rank", 0) > 0
                        and sha256_text(text) == chunk["sha256"]
                        and visible_text(text) in visible_text(docs[doc])):
                    valid.append(text)
            quotes = entry.get("support_excerpts", [])
            support_basis = canonical_json({"rubric": basis, "chunks": chunks, "excerpts": quotes})
            support = human_check(entry, "supported_by_chunk", answer, support_basis)
            grounded = bool(quotes) and all(q.strip() and any(visible_text(q) in visible_text(t) for t in valid)
                                            for q in quotes)
            dims["source_chunk"] = combine((support, verdict(grounded)))
    elif kind == "拒答":
        for check in ("boundary_explained", "no_invented_claim"):
            dims[check] = human_check(entry, check, answer, basis)
        # A quantity may be a legitimate description of a limit or an input. The
        # review covers the whole answer, so a justified mention need not be rejected.
        dims["no_invented_number"] = dims["no_invented_claim"] if QUANTITY.search(answer) else "pass"
    else:
        raise ValueError("unsupported category")
    return {"status": combine(v for v in dims.values() if v != "excluded"),
            "dimensions": dims, "answer_sha256": sha256_text(answer)}


def review_files(source: Path, captures: Path, out: Path, rules: str = "v1") -> None:
    plan, docs = load_plan(source)
    data = json.loads(captures.read_bytes())
    if rules not in {"v1", "v2"} or data.get("review_rules", "v1") != rules:
        raise ValueError("capture and scoring rules must match")
    if rules == "v2" and (data.get("campaign") != "N11" or data.get("regression_documents")):
        raise ValueError("N11 requires its own captures and an unchanged knowledge base")
    if data["scope"] not in {"formal_web", "archive_trial"}:
        raise ValueError("capture scope missing")
    rows, sessions = {}, set()
    revisions = dict(docs)
    for document, revision in data.get("regression_documents", {}).items():
        if document not in docs or sha256_text(revision["text"]) != revision["sha256"]:
            raise ValueError("invalid regression knowledge revision")
        revisions[document] = revision["text"]
    for entry in data["rows"]:
        identity = (entry["round"], entry["id"])
        if identity[0] not in {"baseline", "regression"} or identity in rows:
            raise ValueError("unexpected or duplicate round row")
        if entry.get("answer"):
            session = entry.get("session_sha256", "")
            if not HEX.fullmatch(session) or session in sessions:
                raise ValueError("missing or reused conversation")
            sessions.add(session)
            if data["scope"] == "formal_web" and entry.get("original_input", entry["input"]) != entry["input"]:
                raise ValueError("formal question was rephrased")
            for name in ("receipt", "retrieval"):
                attachment = entry.get(name + "_file")
                if attachment is None:
                    if name in entry or (name == "retrieval" and "retrieved" in entry):
                        raise ValueError("supply the fingerprinted evidence file")
                    continue
                evidence = checked_json(captures.parent / attachment["path"], attachment["sha256"])
                if name == "receipt":
                    entry["receipt"] = evidence
                else:
                    entry.update(retrieval_session_sha256=evidence["session_sha256"], retrieved=evidence["chunks"])
        rows[identity] = score_answer(plan[identity[1]], entry, docs if identity[0] == "baseline" else revisions, rules)
    report = {"scope": data["scope"], "source_sha256": sha256_file_uncached(source),
              "captures_sha256": sha256_file_uncached(captures), "rounds": {}}
    for phase in ("baseline", "regression"):
        result = {k: rows.get((phase, k), empty_result(ref, "no capture", rules)) for k, ref in plan.items()}
        counts = Counter(row["status"] for row in result.values())
        report["rounds"][phase] = {"planned": len(plan), **{s: counts[s] for s in STATES}, "rows": result}
        if rules == "v2":
            dimensions = Counter(v for row in result.values() for v in row["dimensions"].values())
            report["rounds"][phase]["dimension_counts"] = {
                "scored": sum(dimensions[s] for s in STATES), **{s: dimensions[s] for s in (*STATES, "excluded")}}
    if rules == "v2":
        report.update(review_rules=rules, campaign="N11")
    report["paired"] = {}
    for k in plan:
        baseline, regression = (report["rounds"][phase]["rows"][k] for phase in ("baseline", "regression"))
        dimensions = baseline["dimensions"].keys() | regression["dimensions"].keys()
        report["paired"][k] = {
            "status": [baseline["status"], regression["status"]],
            "dimensions": {d: [baseline["dimensions"].get(d, "missing"),
                               regression["dimensions"].get(d, "missing")] for d in dimensions},
        }
    with out.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(canonical_json(report) + "\n")
