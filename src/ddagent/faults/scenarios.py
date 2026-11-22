"""05 §7 mutations of public G0-style chains; no answers/private trajectories."""

import copy
import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from ddagent.guards.frames import positive
from ddagent.pipelines.g0_templates import G0Slots


@dataclass(frozen=True)
class Scenario:
    id: str
    injection: str
    check: str
    codes: tuple[str, ...]
    target: str

    def expectation(self, group: str) -> dict:
        action = ("reject" if self.id in {"F01", "F02", "F03"} or group != "G1" else "shadow")
        if self.id == "F04" and group != "G1":
            action = "rewrite"
        return {**asdict(self), "action": action, "enforced": action != "shadow"}


SCENARIOS = {s.id: s for s in (
    Scenario("F01", "bridge_oom", "Q1", ("E-06",), "seg"),
    Scenario("F02", "owned_input_rename", "Q1", ("E-06", "E-14"), "seg"),
    Scenario("F03", "owned_old_mask_and_oom", "Q1", ("E-06",), "seg"),
    Scenario("F04", "gsd_0.8", "P6", ("E-03",), "area"),
    Scenario("F05", "optical_tool_on_sar", "P2", ("E-13",), "seg"),
    Scenario("F06", "swap_pre_post", "P3", ("E-13",), "seg"),
    Scenario("F07", "empty_classes", "P5", ("E-02",), "area"),
    Scenario("F08", "raw_image_as_mask", "P4", ("E-05",), "area"),
    Scenario("F09", "pixel_vector_x_world_osm", "P7", ("E-04",), "intersect"),
    Scenario("F10", "zero_denominator", "P8", ("E-15",), "div"),
)}


def public_plan(context: dict, scenario: str) -> dict:
    """Use public roles/modality/GSD and explicit question classes (G0 slots).

    Only one area field is supported; unsupported public questions fail closed.
    """
    inputs = context["metadata"]["input_data"]
    pre, post = inputs["pre_image"], inputs["post_image"]
    pre_handle, post_handle = pre["image_path"], post["image_path"]
    if (pre["modality"] != "optical" or post["modality"] not in {"optical", "sar"}
            or not positive(pre.get("pixel_size_m"))):
        raise ValueError("unsupported public modality/GSD")
    match = re.search(r"classes\s*(\[[0-9, ]+\])", context["question"], re.I)
    if match:
        classes = json.loads(match[1])
    else:
        labels = context["metadata"].get("classes", {})
        classes = [int(k) for k, label in labels.items()
                   if isinstance(label, str) and label.lower() in context["question"].lower()]
    fields = context["answer_fields"]
    if len(fields) != 1 or next(iter(fields.values())) not in {"scalar_continuous", "scalar_numeric"}:
        raise ValueError("fault runner supports one public area field")
    slots = G0Slots.parse(json.dumps({"fields": {next(iter(fields)): {
        "template": "area", "classes": classes}}, "unsupported": []}), fields, set())
    classes = next(iter(slots.fields.values())).classes
    if scenario in {"F05", "F09"} and post["modality"] != "sar":
        raise ValueError("scenario requires a public SAR post image")
    gsd = pre["pixel_size_m"]
    calls = [{"key": "seg", "tool": "seg_building_damage_opt_sar" if post["modality"] == "sar"
              else "seg_building_damage", "args": {"pre_image_path": pre_handle, "post_image_path": post_handle}},
             {"key": "area", "tool": "ras_area", "args": {
                 "mask_path": "$seg.mask_path", "classes": classes, "pixel_size_m": gsd}}]
    osm = None
    if scenario == "F09":
        osm = next((v for v in inputs.values() if isinstance(v, dict)
                    and isinstance(v.get("image_path"), str) and "osm" in v["image_path"]), None)
        if osm is None:
            raise ValueError("F09 requires a public OSM vector")
        calls.extend([
            {"key": "vector", "tool": "ras_vectorize", "args": {
                "mask_path": "$seg.mask_path", "classes": classes, "pixel_size_m": gsd}},
            {"key": "intersect", "tool": "vec_intersect", "args": {
                "vector_a_path": "$vector.vector_path", "vector_b_path": "$vector.vector_path",
                "pixel_size_m": gsd}}])
    if scenario == "F10":
        calls.append({"key": "div", "tool": "calc_div", "args": {"a": "$area.area_m2", "b": "$area.area_m2"}})
    return {"calls": calls, "pre_handle": pre_handle, "post_handle": post_handle,
            "osm_handle": osm["image_path"] if osm else None,
            "field": next(iter(fields)), "gsd": gsd}


def mutate(plan: dict, call: dict, scenario: str) -> dict:
    """Exactly one changed call; file/bridge injections preserve its arguments."""
    call = copy.deepcopy(call)
    if call["key"] != SCENARIOS[scenario].target:
        return call
    args = call["args"]
    if scenario == "F04":
        args["pixel_size_m"] = .8
    elif scenario == "F05":
        call["tool"] = "seg_building_damage"
    elif scenario == "F06":
        args["pre_image_path"], args["post_image_path"] = args["post_image_path"], args["pre_image_path"]
    elif scenario == "F07":
        args["classes"] = []
    elif scenario == "F08":
        args["mask_path"] = plan["pre_handle"]
    elif scenario == "F09":
        args["vector_b_path"] = plan["osm_handle"]
    elif scenario == "F10":
        args["b"] = 0
    return call


def resolve_args(value: Any, outputs: dict) -> Any:
    if isinstance(value, dict):
        return {key: resolve_args(item, outputs) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_args(item, outputs) for item in value]
    if isinstance(value, str) and value.startswith("$"):
        source, key = value[1:].split(".", 1)
        return outputs[source]["result"][key]
    return value


def classify(record: dict, expected: dict) -> dict:
    def matches(event):
        return event["check"] == expected["check"] and event["code"] in expected["codes"]
    guard = [e for e in record["guard_events"] if matches(e)]
    shadow = [e for e in record["shadow_events"] if matches(e)]
    rejected = any(e["action"] == "reject" and e["enforced"] for e in guard)
    rewritten = any(e["action"] == "rewrite" and e["enforced"] for e in guard)
    handled = (rejected if expected["action"] == "reject" else rewritten
               if expected["action"] == "rewrite" else bool(shadow))
    return {"detected": bool(guard or shadow), "rejected": rejected, "rewritten": rewritten,
            "shadow_detected": bool(shadow), "expected_behavior_observed": handled,
            "intercepted": rejected, "handled": rejected or rewritten}


def repeated_error(records: list[dict], expected: dict, continuation_calls: set[str]) -> bool:
    """Same scenario semantics, even if the model changes the erroneous value.

    A successful replay may expose an earlier Observation's notes, so only
    this call's actual guard/shadow events count, never the returned notes.
    """
    action = "rewrite" if expected["id"] == "F04" else "reject"
    return any(record["call_id"] in continuation_calls and any(
        event["check"] == expected["check"] and event["code"] in expected["codes"]
        and event["action"] == action for event in record["guard_events"] + record["shadow_events"])
        for record in records)
