"""Gold-side inventory; output contains IDs, counts and headers, never answers."""

import csv
import io
from collections import Counter
from pathlib import Path

from ddagent.data.dora_compat import PATH_SUFFIXES
from ddagent.data.event_deviation import audit_event_deviation, validate_deviation_document
from ddagent.data.events import event_id_from_sample
from ddagent.data.gold import iter_gold_samples, iter_gold_steps, iter_gold_tasks, source_task_hashes
from ddagent.data.io import contained_path, image_relative, json_bytes, publish_files
from ddagent.data.task_identity import project_task_id
from ddagent.hashing import sha256_bytes, sha256_file_uncached
from ddagent.raster.inspect import inspect_raster
from ddagent.timeutil import utc_now_iso

SEG_TOOLS = {"seg.building_damage", "seg.building_damage_opt_sar"}
GATEWAY_TOOLS = ["meta_inspect_scene", "ledger_list_artifacts", "task_submit_answer", "task_open"]
COLUMNS = ["question_id", "sample_id", "event_id", "task_stem", "task_category", "task_category_code",
           "n_steps", "tools", "pre_modality", "post_modality", "has_vector_layer", "pre_format",
           "post_format", "pre_has_crs", "qualifying"]


def _paths(value: object):
    if isinstance(value, dict):
        for item in value.values():
            yield from _paths(item)
    elif isinstance(value, list):
        for item in value:
            yield from _paths(item)
    elif isinstance(value, str) and value.lower().endswith(PATH_SUFFIXES):
        yield value


def build_inventory(data_full: str | Path, overrides: dict[str, str] | None = None, *,
                    event_count_deviation: dict | None = None, header_scope: str = "all") -> tuple[list[dict], dict]:
    if header_scope not in {"all", "qualifying"}:
        raise ValueError("header_scope must be all or qualifying")
    root = Path(data_full)
    rows = []
    samples = {sample["sample_id"] for _, sample in iter_gold_samples(root)}
    sources = source_task_hashes(root)
    if event_count_deviation is not None:
        validate_deviation_document(event_count_deviation)
    # Parse every task's eligibility before allowing any unmapped sample through.
    tasks = [(source, sample, index, task, [s["call"] for s in iter_gold_steps(task)])
             for source, sample, index, task in iter_gold_tasks(root)]
    resolved = {s: (overrides or {}).get(s) for s in samples} if event_count_deviation is not None else {
        s: event_id_from_sample(s, overrides) for s in samples}
    eligibility = [{"sample_id": sample["sample_id"], "event_id": resolved[sample["sample_id"]],
                    "qualifying": bool(SEG_TOOLS.intersection(tools))}
                   for _, sample, _, _, tools in tasks]
    approval = audit_event_deviation(event_count_deviation, eligibility, sources, overrides or {},
                                     sample_ids=samples) if event_count_deviation is not None else None
    events = {e for e in resolved.values() if e is not None}
    headers = {}
    for source, sample, index, task, tools in tasks:
        event = resolved[sample["sample_id"]]
        data = sample.get("input_data", {})
        head = {}
        for role in ("pre_image", "post_image"):
            inspect_header = event is not None and (header_scope == "all" or bool(SEG_TOOLS.intersection(tools)))
            inputs = list(_paths(data.get(role, {}))) if inspect_header else []
            if not inputs:
                head[role] = {"format": None, "crs": None}
                continue
            if len(inputs) > 1:
                raise ValueError("inventory found ambiguous image paths for pre/post role")
            path = contained_path(root, image_relative(inputs[0]))
            if path not in headers:
                headers[path] = inspect_raster(path).model_dump()
            head[role] = headers[path]
        rows.append({"question_id": project_task_id(source.stem, sample['sample_id'], index), "sample_id": sample["sample_id"],
                     "event_id": event, "task_stem": source.stem, "task_category": task["task_category"],
                     "task_category_code": task["task_category_code"], "n_steps": len(tools),
                     "tools": "|".join(tools), "pre_modality": data.get("pre_image", {}).get("modality"),
                     "post_modality": data.get("post_image", {}).get("modality"),
                     "has_vector_layer": any(p.lower().endswith((".geojson", ".json", ".shp")) for p in _paths(data)),
                     "pre_format": head["pre_image"]["format"], "post_format": head["post_image"]["format"],
                     "pre_has_crs": (head["pre_image"]["crs"] is not None) if inspect_header else None,
                     "qualifying": bool(SEG_TOOLS.intersection(tools))})
    rows.sort(key=lambda r: r["question_id"])
    frequencies = Counter(tool for row in rows if row["qualifying"] for tool in row["tools"].split("|") if tool)
    summary = {"total_questions": len(rows), "qualifying_questions": sum(r["qualifying"] for r in rows),
               "all_event_count": len(events), "event_count_matches_45": len(events) == 45,
               "source_tasks_sha256": dict(sorted(sources.items())), "tool_frequencies": dict(sorted(frequencies.items())),
               "counts": {key: dict(sorted(Counter(str(r[key]) for r in rows).items()))
                          for key in ("task_stem", "task_category_code", "pre_modality", "post_modality", "event_id")},
               "warnings": [] if len(events) == 45 else ["event count differs from 45; review before splitting"]}
    summary["header_scope"] = header_scope
    if approval is not None:
        summary["event_count_deviation"] = approval
        summary["unresolved_sample_count"] = len(approval["unresolved_samples"])
        summary["unresolved_header_policy"] = "excluded nonqualifying unresolved samples; headers not read"
    return rows, summary


def write_inventory(directory: Path, rows: list[dict], summary: dict) -> None:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    content = stream.getvalue().encode("utf-8")
    publish_files({directory / "inventory.csv": content,
                   directory / "summary.json": json_bytes({**summary, "inventory_sha256": sha256_bytes(content)})})


def verify_planning_whitelist(summary: dict, rows: list[dict]) -> dict:
    """Recompute coverage from the exact persisted planning artifact, not a summary flag."""
    from ddagent.schemas.tool_contracts import Whitelist

    path = Path(summary["whitelist_out"])
    if sha256_file_uncached(path) != summary["whitelist_sha256"]:
        raise ValueError("planning whitelist changed since inventory")
    try:
        document = Whitelist.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError("invalid planning whitelist") from None
    qualifying = [r for r in rows if r["qualifying"]]
    if not qualifying:
        raise ValueError("no qualifying questions")
    coverage = sum(set(r["tools"].split("|")) <= set(document.tools) for r in qualifying) / len(qualifying)
    if coverage < .95 or summary.get("whitelist_coverage") != coverage:
        raise ValueError("planning whitelist requires >=95% complete-question coverage")
    return {"path": str(path), "sha256": summary["whitelist_sha256"], "coverage": coverage,
            "dora_tool_limit": summary["dora_tool_limit"], "selection": summary["whitelist_selection"],
            "planning_tools_sha256": summary.get("planning_tools_sha256")}


def draft_whitelist(rows: list[dict], *, known_tools: set[str] | None = None,
                    max_dora_tools: int = 11, selected_tools: list[str] | None = None) -> dict:
    from ddagent.schemas.tool_contracts import MAX_DORA_TOOLS

    if type(max_dora_tools) is not int or not 1 <= max_dora_tools <= MAX_DORA_TOOLS:
        raise ValueError("max_dora_tools must be between 1 and 62")
    qualifying = [row["tools"].split("|") for row in rows if row["qualifying"]]
    if not qualifying:
        raise ValueError("no qualifying questions")
    frequencies = Counter(tool for tools in qualifying for tool in tools if tool)
    if known_tools is not None and frequencies.keys() - known_tools:
        raise ValueError("unknown tools in qualifying trajectory")
    if selected_tools is not None:
        if (not isinstance(selected_tools, list) or not selected_tools or
                any(not isinstance(t, str) or not t.strip() for t in selected_tools) or
                len(set(selected_tools)) != len(selected_tools) or len(selected_tools) > max_dora_tools):
            raise ValueError("explicit planning tools must be unique nonempty names within dora_tool_limit")
        if known_tools is None or set(selected_tools) - known_tools:
            raise ValueError("explicit planning tools contain unknown tools")
    selected = list(selected_tools) if selected_tools is not None else []
    coverage = 0.0
    for tool in ([] if selected_tools is not None else sorted(frequencies, key=lambda t: (-frequencies[t], t))[:max_dora_tools]):
        selected.append(tool)
        coverage = sum(set(tools) <= set(selected) for tools in qualifying) / len(qualifying)
        if coverage >= 0.95:
            break
    if selected_tools is not None:
        coverage = sum(set(tools) <= set(selected) for tools in qualifying) / len(qualifying)
    limit_note = f"; dora_tool_limit={max_dora_tools}" if max_dora_tools != 11 else ""
    method = "explicit approved planning tools" if selected_tools is not None else "frequency descending, lexical ties"
    return {"tools": selected, "gateway_tools": GATEWAY_TOOLS, "approved_by": None,
            "source": f"inventory: complete-question coverage={coverage:.6f}; {method}{limit_note}",
            "coverage": coverage, "coverage_target_met": coverage >= 0.95,
            "generated_at": utc_now_iso()}
