"""Small offline copies/adaptations of DORA v1.1, Apache-2.0.

Source commit 0463254facde24302fa4fef360975f6d1f195eee:
* dora/benchmark.py L14–22: TASKS, PATH_SUFFIXES (copied).
* dora/benchmark.py L46–55: normalize_classes_for_tools (copied).
* dora/agent/mcp_tools.py L122–140: required_tool_names traversal (adapted).
* dora/tools/analysis.py L378–394, L582: nested call/tool aliases (adapted).
* dora/tools/analysis.py L627–642: reduce consumes values/field, not calls.
Unlike DORA's set, iter_steps preserves occurrence order and rejects malformed
wrappers. This is a planning inventory traversal, not an execution expansion:
loop templates are counted once, without applying bindings or multiplying by
iterations. Wrappers are excluded from step counts and tool frequencies.
"""

import copy
from collections.abc import Iterator
from typing import Any

TASKS = {
    "t1": "t1_perception_and_assessment",
    "t2": "t2_spatial_relation_analysis",
    "t3": "t3_operational_planning",
    "t4": "t4_multi_temporal_reasoning",
    "t5": "t5_multi_modal_report_synthesis",
}
PATH_SUFFIXES = (".png", ".tif", ".tiff", ".jpg", ".jpeg", ".geojson", ".json", ".shp")
WRAPPERS = {"tool.loop", "tool.reduce"}


def normalize_classes_for_tools(classes: dict[str, Any]) -> tuple[dict, str]:
    mapped = copy.deepcopy(classes)
    note = ""
    roads = mapped.get("roads")
    if isinstance(roads, dict) and {str(k) for k in roads} == {"10", "11", "12"}:
        mapped["roads"] = {"1": "intact", "2": "flooded", "3": "blocked"}
        note = "Road segmentation tool outputs classes 1/2/3 (intact/flooded/blocked)."
    return mapped, note


def iter_steps(trajectory: list[dict]) -> Iterator[dict]:
    """Inventory planning calls; never infer executable loop iterations."""
    def visit(nodes, *, inside_calls=False):
        if not isinstance(nodes, list):
            raise ValueError("trajectory must be a list")
        for step in nodes:
            if not isinstance(step, dict):
                raise ValueError("trajectory step must be a mapping")
            name = step.get("call") or step.get("name")
            if not name and inside_calls:
                name = step.get("tool")
            if not isinstance(name, str) or not name.split("(", 1)[0].strip():
                raise ValueError("trajectory step requires a tool name")
            name = name.split("(", 1)[0].strip()
            args = step.get("args") if isinstance(step.get("args"), dict) else step.get("inputs")
            nested = args.get("calls") if isinstance(args, dict) else None
            # Actual reduce records have no nested body, even at the end of a
            # trajectory. The official evaluator excludes them (L663–686).
            reduction = (name == "tool.reduce" and isinstance(args, dict) and "calls" not in args
                         and isinstance(args.get("values"), (list, str))
                         and isinstance(args.get("field"), str) and bool(args["field"]))
            if name in WRAPPERS:
                if not reduction and (not isinstance(nested, list) or not nested):
                    raise ValueError("wrapper requires nonempty args.calls or reduce values/field")
            else:
                yield {**step, "call": name}
            if nested is not None:
                yield from visit(nested, inside_calls=True)

    yield from visit(trajectory)
