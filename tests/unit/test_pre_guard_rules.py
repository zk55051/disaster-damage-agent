"""03 §5 rule matrix: at least three positive/negative cases, both dispositions."""

import copy
from dataclasses import replace

import pytest

from ddagent.dora_bridge.normalize import normalize_tool_arguments
from ddagent.guards.pre import RULES, Rewrite, run_pre_guard
from ddagent.guards.profiles import PRE_CHECKS, Profile

SEG = {"pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"}
AREA = {"mask_path": "@s0.mask_path", "pixel_size_m": .3, "classes": [3]}
VECTOR = {"vector_a_path": "@s1.vector_path", "vector_b_path": "@s1.vector_path"}


def prepare(c, check, case):
    """Named table rows change metadata, never implementation or rule results."""
    name, args = "calc.div", {"a": 4, "b": 2}
    if check == "P1":
        if case == "float":
            args = {"a": .5, "b": 2.}
        elif case == "json_list":
            name, args = "ras.area", normalize_tool_arguments({**AREA, "classes": "[1,3]"})
        elif case == "missing":
            args = {"a": 1}
        elif case == "extra":
            args["extra"] = 9
        elif case == "bool":
            args["a"] = True
    elif check == "S0":
        name, args = "seg.building_damage", dict(SEG)
        if case == "artifact":
            name, args = "ras.area", dict(AREA)
        elif case == "vector":
            name, args = "vec.buffer", {"vector_path": "@in.osm.path", "meter": 2}
        elif case == "foreign":
            args["pre_image_path"] = "@s99.mask_path"
        elif case == "raw":
            args["pre_image_path"] = "C:/private/pre.tif"
        elif case == "url":
            args["post_image_path"] = "https://example.invalid/image.tif"
    elif check in {"P2", "P3"}:
        name, args = "seg.building_damage", dict(SEG)
        if case == "sar_ok":
            name, c.post.declared.modality = "seg.building_damage_opt_sar", "sar"
        elif case == "bands":
            c.post.file.bands = 4  # P2 requires shape, not a speculative channel rule.
        elif case == "post_sar":
            c.post.declared.modality = "sar"
        elif case == "pre_sar":
            c.pre.declared.modality = "sar"
        elif case == "small":
            c.post.file = c.small_header
        elif case == "missing_time":
            c.post.declared.timestamp = None
        elif case == "timezone":
            c.pre.declared.timestamp = "2025-12-31T23:00:00Z"
        elif case == "swapped":
            args = {"pre_image_path": SEG["post_image_path"], "post_image_path": SEG["pre_image_path"]}
        elif case == "reversed_time":
            c.pre.declared.timestamp = "2026-03-01T00:00:00Z"
        elif case == "equal_time":
            c.post.declared.timestamp = c.pre.declared.timestamp
    elif check == "P4":
        name, args = "ras.area", dict(AREA)
        if case == "vector":
            name, args = "vec.connected_components", {"vector_path": c.vector.handle}
        elif case == "input_vector":
            name, args = "vec.buffer", {"vector_path": c.osm.handle, "meter": 1}
        elif case == "raw_image":
            args["mask_path"] = c.pre.handle
        elif case == "wrong_kind":
            args["mask_path"] = c.vector.handle
        elif case == "failed":
            c.mask.call_id = "c-0099"
        elif case == "foreign_scope":
            c.mask.key = "foreign/synthetic_task0/a1/" + c.mask.handle
    elif check == "P5":
        name, args = "ras.area", dict(AREA)
        args["classes"] = {"one": [1], "two": [2, 3], "three": [1, 2, 3],
                           "empty": [], "outside": [4], "background": [0], "duplicate": [3, 3]}[case]
    elif check == "P6":
        name, args = "ras.area", dict(AREA)
        if case == "header":
            c.pre.declared.pixel_size_m = None
        elif case == "optional_missing":
            name, args = "ras.vectorize", {"mask_path": c.mask.handle, "classes": [3]}
        elif case in {"wrong", "zero", "negative"}:
            args["pixel_size_m"] = {"wrong": .8, "zero": 0, "negative": -1}[case]
        elif case in {"no_source", "optional_no_source"}:
            c.pre.declared.pixel_size_m, c.pre.file.is_projected = None, False
            if case == "optional_no_source":
                name = "ras.vectorize"
        elif case == "mismatch":
            c.pre.file.transform[0], c.pre.file.transform[4] = .6, -.6
        elif case == "world":
            name, args = "vec.intersect", {**VECTOR, "pixel_size_m": .8}
        elif case == "chain":
            c.vector.frame = "pixel:" + c.pre.handle
            name, args = "vec.intersect", {**VECTOR, "pixel_size_m": .8}
    elif check == "P7":
        name, args = "vec.intersect", {**VECTOR, "vector_b_path": c.osm.handle}
        c.vector.frame = "world:EPSG:4326"
        if case == "pixel_same":
            c.vector.frame = "pixel:" + c.pre.handle
            args = dict(VECTOR)
        elif case == "world_different":
            c.vector.frame = "world:EPSG:32628"
        elif case in {"pixel_world", "world_pixel"}:
            c.vector.frame = "pixel:" + c.pre.handle
            if case == "world_pixel":
                args = {"vector_a_path": c.osm.handle, "vector_b_path": c.vector.handle}
        elif case == "different_grids":
            c.vector.frame, c.osm.frame = "pixel:A", "pixel:B"
        elif case == "unknown":
            c.vector.frame = "unknown"
    elif check == "P8":
        if case in {"distance", "zero_distance", "negative_distance"}:
            name, args = "vec.buffer", {"vector_path": c.osm.handle,
                "meter": {"distance": .1, "zero_distance": 0, "negative_distance": -1}[case]}
        elif case == "negative_denominator":
            args["b"] = -1
        elif case == "zero":
            args["b"] = 0
    return c.context(name, args)


ROWS = {
    "P1": (["integer", "float", "json_list"], ["missing", "extra", "bool"]),
    "S0": (["input", "artifact", "vector"], ["foreign", "raw", "url"]),
    "P2": (["optical", "sar_ok", "bands"], ["post_sar", "pre_sar", "small"]),
    "P3": (["ordered", "missing_time", "timezone"], ["swapped", "reversed_time", "equal_time"]),
    "P4": (["mask", "vector", "input_vector"], ["raw_image", "wrong_kind", "failed", "foreign_scope"]),
    "P5": (["one", "two", "three"], ["empty", "outside", "background"]),
    "P6": (["declared", "header", "optional_missing"], ["wrong", "zero", "negative", "no_source"]),
    "P7": (["world_same", "pixel_same", "world_different"], ["pixel_world", "world_pixel", "different_grids"]),
    "P8": (["positive", "negative_denominator", "distance"], ["zero", "zero_distance", "negative_distance"]),
}
CASES = [(check, case, bad) for check, sides in ROWS.items()
         for bad, names in enumerate(sides) for case in names]


@pytest.mark.parametrize("mode", ["enforce", "shadow"])
@pytest.mark.parametrize("check,case,bad", CASES)
def test_rule_matrix(pre_case, check, case, bad, mode):
    c = pre_case
    ctx = prepare(c, check, case)
    before = copy.deepcopy((ctx.args, c.registry.inputs, c.registry.artifacts))
    rule = next(rule for rule in RULES if rule.__name__ == "check_" + check)
    direct = rule(ctx)
    events = [item.event if isinstance(item, Rewrite) else item for item in direct]
    assert copy.deepcopy((ctx.args, c.registry.inputs, c.registry.artifacts)) == before
    assert any(e.action in {"reject", "rewrite"} for e in events) == bool(bad or case == "optional_missing")
    profile = Profile(frozenset({check}) if mode == "enforce" else frozenset(),
                      PRE_CHECKS - {check} if mode == "enforce" else PRE_CHECKS, "shadow")
    result = run_pre_guard(ctx, profile)
    target = [e for e in result.guard_events + result.shadow_events if e.check == check]
    assert [(e.code, e.action) for e in target] == [(e.code, e.action) for e in events[:len(target)]]
    assert target or not events
    assert all(e.enforced == (mode == "enforce" or check in {"P1", "S0"}) for e in target)
    if mode == "shadow":
        assert result.bindings == []
        for name, value in ctx.args.items():
            if name not in ctx.records:
                assert result.resolved_args[name] == value


@pytest.mark.parametrize("check,case,action", [
    ("P5", "duplicate", "rewrite"), ("P6", "optional_no_source", "warn"),
    ("P6", "mismatch", "warn"), ("P6", "world", "info"),
    ("P6", "chain", "rewrite"), ("P7", "unknown", "warn"),
])
@pytest.mark.parametrize("mode", ["enforce", "shadow"])
def test_rewrite_warning_and_info_details(pre_case, check, case, action, mode):
    ctx = prepare(pre_case, check, case)
    profile = Profile(PRE_CHECKS if mode == "enforce" else frozenset(),
                      PRE_CHECKS if mode == "shadow" else frozenset(), "shadow")
    result = run_pre_guard(ctx, profile)
    events = result.guard_events if mode == "enforce" else result.shadow_events
    assert any(e.check == check and e.action == action for e in events)
    if mode == "shadow":
        assert result.bindings == []
        assert all(result.resolved_args[k] == v for k, v in ctx.args.items() if k not in ctx.records)
    elif case == "duplicate":
        assert result.resolved_args["classes"] == [3]
    elif case == "optional_no_source":
        assert "pixel_size_m" not in result.resolved_args and result.bindings == []
    elif case == "chain":
        assert result.bindings[0].model_dump() == {"arg": "pixel_size_m", "llm_value": .8,
            "bound_value": .3, "source": "input_data.pre_image.pixel_size_m"}
    elif case == "world":
        assert result.resolved_args["pixel_size_m"] == .8 and result.bindings == []


def test_fixed_order_first_reject_and_shadow_runs_all(pre_case):
    c = pre_case
    ctx = c.context("ras.area", {**AREA, "classes": [], "pixel_size_m": .8})
    enforced = run_pre_guard(ctx, Profile(PRE_CHECKS, frozenset(), "shadow"))
    assert [e.check for e in enforced.guard_events] == ["P5"]
    shadow = run_pre_guard(ctx, Profile(frozenset(), PRE_CHECKS, "shadow"))
    assert [e.check for e in shadow.shadow_events] == ["P5", "P6"]
    assert [r.__name__ for r in RULES] == ["check_P1", "check_S0", *[f"check_P{i}" for i in range(2, 9)]]
    ctx = replace(ctx, args={**ctx.args, "mask_path": "C:/untrusted.tif", "extra": 1})
    assert run_pre_guard(ctx, Profile(frozenset(), PRE_CHECKS, "off")).guard_events[0].check == "P1"


def test_required_gsd_missing_is_p1_not_silently_filled(pre_case):
    result = run_pre_guard(pre_case.context("ras.area", {"mask_path": "@s0.mask_path", "classes": [3]}),
                           Profile(PRE_CHECKS, frozenset(), "shadow"))
    assert result.error.code == "E-01" and result.guard_events[0].check == "P1"
