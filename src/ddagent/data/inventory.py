"""Gold-side inventory; output contains IDs, counts and headers, never answers."""

import csv
import io
from collections import Counter
from pathlib import Path

from ddagent.data.dora_compat import PATH_SUFFIXES
from ddagent.data.events import event_id_from_sample
from ddagent.data.gold import iter_gold_samples, iter_gold_steps, iter_gold_tasks, source_task_hashes
from ddagent.data.io import contained_path, image_relative, json_bytes, publish_files
from ddagent.data.task_identity import project_task_id
from ddagent.hashing import sha256_bytes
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


def build_inventory(data_full: str | Path, overrides: dict[str, str] | None = None) -> tuple[list[dict], dict]:
    root = Path(data_full)
    rows = []
    events = {event_id_from_sample(sample["sample_id"], overrides) for _, sample in iter_gold_samples(root)}
    sources = source_task_hashes(root)
    headers = {}
    for source, sample, index, task in iter_gold_tasks(root):
        event = event_id_from_sample(sample["sample_id"], overrides)
        tools = [step["call"] for step in iter_gold_steps(task)]
        data = sample.get("input_data", {})
        head = {}
        for role in ("pre_image", "post_image"):
            inputs = list(_paths(data.get(role, {})))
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
                     "pre_has_crs": head["pre_image"]["crs"] is not None,
                     "qualifying": bool(SEG_TOOLS.intersection(tools))})
    rows.sort(key=lambda r: r["question_id"])
    frequencies = Counter(tool for row in rows if row["qualifying"] for tool in row["tools"].split("|") if tool)
    summary = {"total_questions": len(rows), "qualifying_questions": sum(r["qualifying"] for r in rows),
               "all_event_count": len(events), "event_count_matches_45": len(events) == 45,
               "source_tasks_sha256": dict(sorted(sources.items())), "tool_frequencies": dict(sorted(frequencies.items())),
               "counts": {key: dict(sorted(Counter(str(r[key]) for r in rows).items()))
                          for key in ("task_stem", "task_category_code", "pre_modality", "post_modality", "event_id")},
               "warnings": [] if len(events) == 45 else ["event count differs from 45; review before splitting"]}
    return rows, summary


def write_inventory(directory: Path, rows: list[dict], summary: dict) -> None:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    content = stream.getvalue().encode("utf-8")
    publish_files({directory / "inventory.csv": content,
                   directory / "summary.json": json_bytes({**summary, "inventory_sha256": sha256_bytes(content)})})


def draft_whitelist(rows: list[dict], *, known_tools: set[str] | None = None,
                    max_dora_tools: int = 11) -> dict:
    from ddagent.schemas.tool_contracts import MAX_DORA_TOOLS

    if type(max_dora_tools) is not int or not 1 <= max_dora_tools <= MAX_DORA_TOOLS:
        raise ValueError("max_dora_tools must be between 1 and 62")
    qualifying = [row["tools"].split("|") for row in rows if row["qualifying"]]
    if not qualifying:
        raise ValueError("no qualifying questions")
    frequencies = Counter(tool for tools in qualifying for tool in tools if tool)
    if known_tools is not None and frequencies.keys() - known_tools:
        raise ValueError("unknown tools in qualifying trajectory")
    selected = []
    coverage = 0.0
    for tool in sorted(frequencies, key=lambda t: (-frequencies[t], t))[:max_dora_tools]:
        selected.append(tool)
        coverage = sum(set(tools) <= set(selected) for tools in qualifying) / len(qualifying)
        if coverage >= 0.95:
            break
    limit_note = f"; dora_tool_limit={max_dora_tools}" if max_dora_tools != 11 else ""
    return {"tools": selected, "gateway_tools": GATEWAY_TOOLS, "approved_by": None,
            "source": f"inventory: complete-question coverage={coverage:.6f}; frequency descending, lexical ties{limit_note}",
            "coverage": coverage, "coverage_target_met": coverage >= 0.95,
            "generated_at": utc_now_iso()}
