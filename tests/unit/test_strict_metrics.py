"""Fabricated trajectories exercise strict semantics independently of DORA leniency."""

import copy
import json
from pathlib import Path

import pytest

from ddagent.eval.np001 import cases
from ddagent.eval.roles import PathRoles, roles_equal
from ddagent.eval.steps import Step
from ddagent.eval.strict import (
    aggregate,
    close,
    compare_parameter,
    evidence_metrics,
    lcs_align,
    parameter_metrics,
)
from ddagent.guards.answer import AnswerLedger
from ddagent.pipelines.rgold import diagnose, steps_of
from ddagent.schemas.calls import ToolCallRecord


def step(i, tool, args, *, output=None, status="SUCCEEDED", executed=True):
    output = output or {}
    return Step(i, tool, status, executed, args, copy.deepcopy(args),
                {k: v for k, v in output.items() if k.endswith("_path")},
                {k: v for k, v in output.items() if not k.endswith("_path")}, output)


@pytest.mark.parametrize("case", cases(), ids=lambda c: c["name"])
def test_np001_strict_rejects_each_wrong_parameter(case):
    gold = steps_of(case["gold"])
    predicted = [step(i, g.tool, p["args"], output=p.get("obs")) for i, (g, p) in
                 enumerate(zip(gold, case["prediction"], strict=True))]
    inputs = {"@in.mask": (("mask",), "/data/correct.tif"),
              "@in.pre": (("pre",), "/d/x_pre.tif"), "@in.post": (("post",), "/d/x_post.tif")}
    measured = parameter_metrics(gold, predicted, inputs, {}, variant="raw")
    assert measured["strict_par_acc"] < 1
    for index, (g, p) in enumerate(zip(gold, predicted, strict=True)):
        for key in g.args:
            if g.args[key] != p.args_raw[key]:
                assert not measured["steps"][index]["parameters"][key]
    if case["name"] == "all wrong":
        assert measured["strict_par_acc"] == 0


def test_lcs_repeated_and_interleaved_earliest_latest():
    assert lcs_align(["a"], ["a", "a"], "earliest") == {0: 0}
    assert lcs_align(["a"], ["a", "a"], "latest") == {0: 1}
    gold = ["a", "b", "a", "c"]
    predicted = ["a", "a", "b", "a", "a", "c", "c"]
    assert lcs_align(gold, predicted, "earliest") == {0: 0, 1: 2, 2: 3, 3: 5}
    assert lcs_align(gold, predicted, "latest") == {0: 1, 1: 2, 2: 4, 3: 6}
    g = steps_of([{"call": "ras.area", "args": {"classes": [3]}, "obs": {}}])
    p = [step(0, "ras.area", {"classes": [2]}), step(1, "ras.area", {"classes": [3]})]
    assert parameter_metrics(g, p, {}, {}, variant="raw")["strict_par_acc"] == 0
    assert parameter_metrics(g, p, {}, {}, variant="resolved")["strict_par_acc"] == 1
    p[0].status, p[0].executed_or_cached = "REJECTED", False
    assert parameter_metrics(g, p, {}, {}, variant="resolved")["alignment"] == {0: 1}
    p[1].status = "REPLAYED"
    assert parameter_metrics(g, p, {}, {}, variant="resolved")["strict_par_acc"] == 0


@pytest.mark.parametrize("gold,pred,kind,expected", [
    ([3, 2, 3], [2, 3], "classes", True), ([3], [True], "classes", False),
    (True, 1, None, False), (1, True, None, False), (1, 1., None, False),
    (.3, .303, "gsd", True), (.3, .30300001, "gsd", False),
    (100., 101.005, "gsd", False), (100., 101., "gsd", True),
    (.3, 0, "gsd", False), (.3, -.3, "gsd", False),
    (0., 1e-9, None, True), (0., 1.00001e-9, None, False),
    (0., 0., "distance_m", False), (2., 2.02, "distance_m", True),
    ({"a": [True, 0.5, {"s": "Ａ! B"}]}, {"a": [True, .5, {"s": "a b"}]}, None, True),
    ({"a": 1}, {"a": 1, "b": 2}, None, False),
    (["a", "b"], ["b", "a"], None, False),
])
def test_parameter_types_and_boundaries(gold, pred, kind, expected):
    roles = PathRoles({}, [], [], {})
    assert compare_parameter(gold, pred, kind=kind, current=0, predicted_step=step(1, "x", {}),
                             roles=roles, placeholder_mode=None) is expected


def test_roles_full_input_priority_ambiguous_basename_and_alignment():
    inputs = {"@in.pre": (("pre",), "a/image.tif"), "@in.post": (("post",), "b/image.tif")}
    gold = steps_of([{"call": "seg.building_damage", "args": {}, "obs": {"mask_path": "/gold/m.tif"}},
                     {"call": "ras.area", "args": {"mask_path": "/gold/m.tif"}, "obs": {}}])
    p = [step(5, "seg.building_damage", {}, output={"mask_path": "/pred/m.tif"}),
         step(7, "seg.building_damage", {}, output={"mask_path": "/pred/other.tif"})]
    roles = PathRoles(inputs, gold, p, {0: 5})
    assert roles.gold_role("a/image.tif", 1) == ("in", ("pre",))
    assert roles.gold_role("image.tif", 1)[0] == "unknown"
    assert roles.pred_role("@in.post", 9) == ("in", ("post",))
    assert roles_equal(roles.gold_role("/gold/m.tif", 1), roles.pred_role("@s5.mask_path", 9))
    assert not roles_equal(roles.gold_role("/gold/m.tif", 1), roles.pred_role("@s7.mask_path", 9))
    assert not roles_equal(("unknown", "same"), ("unknown", "same"))
    assert roles.pred_role("/pred/m.tif", 4)[0] == "unknown"


def test_placeholders_use_aligned_prediction_output_and_recursion():
    gold = steps_of([{"call": "ras.area", "args": {}, "obs": {"area_m2": 100, "nested": {"x": [5]}}},
        {"call": "calc.div", "args": {"a": "<area_m2> from trajectory[0].obs", "b": {"x": "<nested.x> from trajectory[0].obs"}}, "obs": {}}])
    p = [step(4, "ras.area", {}, output={"area_m2": 20, "nested": {"x": [9]}}),
         step(8, "calc.div", {"a": 20, "b": {"x": [9]}})]
    result = parameter_metrics(gold, p, {}, {}, variant="resolved", placeholder_mode="expanded")
    assert result["strict_par_acc"] == 1
    p[1].args_resolved["a"] = 100
    assert not parameter_metrics(gold, p, {}, {}, variant="resolved", placeholder_mode="expanded")["steps"][1]["parameters"]["a"]
    with pytest.raises(ValueError, match="Q004"):
        parameter_metrics(gold, p, {}, {}, variant="resolved")
    p[0].executed_or_cached = False
    assert not parameter_metrics(gold, p, {}, {}, variant="resolved", placeholder_mode="expanded")["steps"][1]["parameters"]["a"]


def test_placeholder_output_path_counts_wiring():
    gold = steps_of([{"call": "seg.building_damage", "args": {}, "obs": {"mask_path": "/gold/m.tif"}},
        {"call": "ras.area", "args": {"mask_path": "<mask_path> from trajectory[0].obs"}, "obs": {}}])
    p = [step(3, "seg.building_damage", {}, output={"mask_path": "/pred/m.tif"}),
         step(8, "ras.area", {"mask_path": "/pred/m.tif"})]
    result = parameter_metrics(gold, p, {}, {}, variant="resolved", placeholder_mode="expanded")
    assert result["upstream_wiring_acc"] == {"numerator": 1, "denominator": 1, "value": 1}
    with pytest.raises(ValueError, match="Q004"):
        parameter_metrics(gold, p, {}, {}, variant="resolved")
    p[0].executed_or_cached = False
    assert not parameter_metrics(gold, p, {}, {}, variant="resolved", placeholder_mode="expanded")["steps"][1]["parameters"]["mask_path"]


def test_wrappers_share_q004_ambiguity_boundary():
    wrapped = {"call": "tool.loop", "args": {"calls": [{"call": "ras.area", "args": {}, "obs": {"x": 1}}]}}
    assert len(steps_of([wrapped])) == 1
    mixed = [wrapped, {"call": "ras.area", "args": {}, "obs": {"x": 1}}]
    assert diagnose({"synthetic": {"trajectory": mixed}})["status"] == "structural_ambiguity"


@pytest.fixture
def evidence_case(pre_case):
    c = pre_case
    template = ToolCallRecord.model_validate(json.loads((Path(__file__).parents[1] / "fixtures/contracts.json").read_text(encoding="utf-8"))["ToolCallRecord"])
    from ddagent.gateway.evidence import scope_of

    def call(i, tool, args, output, outputs):
        return template.model_copy(deep=True, update={"call_id": f"c-{i:04d}", "step_idx": i,
            "tool": tool, "scope": scope_of(c.state), "status": "SUCCEEDED", "llm_raw_args": args,
            "resolved_args": None, "bindings": [], "raw_output": output, "outputs": outputs})
    c.calls = [call(0, "seg.building_damage", {"pre_image_path": c.pre.handle, "post_image_path": c.post.handle},
                    {"mask_path": c.mask.path}, [c.mask.handle]),
               call(1, "ras.vectorize", {"mask_path": c.mask.handle, "classes": [3]},
                    {"count": 4, "total_area_m2": 10.}, [c.vector.handle])]
    c.answer_ledger = AnswerLedger(c.registry, c.contracts.tools, scope_of(c.state))
    c.steps = [step(0, "seg.building_damage", {}, output={"mask_path": c.mask.path}),
               step(1, "ras.vectorize", {}, output={"count": 4, "total_area_m2": 10.})]
    return c


def evidence(c, answer, refs, fields=None):
    return evidence_metrics(answer, refs, fields or {"area": "scalar_continuous"}, c.answer_ledger, c.calls, c.steps)


def test_evidence_validity_completion_and_unsupported_are_independent(evidence_case):
    c = evidence_case
    result = evidence(c, {"area": 10.}, {"area": "@s1.total_area_m2"})
    assert result["evidence_validity"]["value"] == result["evidence_completion"]["value"] == 1
    assert result["unsupported_assertion_rate"]["value"] == 0
    c.calls[1].llm_raw_args.pop("classes")
    result = evidence(c, {"area": 10.}, {"area": "@s1.total_area_m2"})
    assert result["evidence_validity"]["value"] == 1 and result["evidence_completion"]["value"] == 0
    assert result["unsupported_assertion_rate"]["value"] == 0
    assert result["answer_guard_events"][0]["check"] == "A2"
    result = evidence(c, {"area": 10.}, {})
    assert result["evidence_validity"]["value"] == 0 and result["unsupported_assertion_rate"]["value"] == 0
    c.calls[0].status = "FAILED"
    result = evidence(c, {"area": 10.}, {"area": "@s1.total_area_m2"})
    assert result["unsupported_assertion_rate"]["value"] == 1 and result["evidence_validity"]["value"] == 1
    assert result["evidence_completion"]["value"] == 0


@pytest.mark.parametrize("value", [True, "999", [], {}, [10], float("nan"), float("inf")])
def test_invalid_nonnull_numeric_fields_stay_in_denominator(evidence_case, value):
    result = evidence(evidence_case, {"area": value}, {})
    assert result["evidence_validity"] == {"numerator": 0, "denominator": 1, "value": 0}
    assert result["evidence_completion"] == {"numerator": 0, "denominator": 1, "value": 0}
    assert result["unsupported_assertion_rate"] == {"numerator": 1, "denominator": 1, "value": 1}
    assert result["fields"][0]["valid_type"] is False


def test_evidence_scalar_dict_refusal_empty_denominator_and_tolerance(evidence_case):
    c = evidence_case
    result = evidence(c, {"stats": {"a": None, "b": None}, "text": None},
        {"stats": {"a": "reason:x", "b": "reason:y"}, "text": "reason:z"},
        {"stats": "scalar_dict", "text": "exact_match"})
    assert result["answerable_refusal_rate"] == {"numerator": 3, "denominator": 3, "value": 1}
    assert result["evidence_validity"]["value"] is None
    assert evidence(c, None, None)["answerable_refusal_rate"]["value"] == 0
    assert evidence(c, {"area": 10.01}, {"area": "@s1.total_area_m2"})["evidence_validity"]["value"] == 1
    assert evidence(c, {"area": 10.010001}, {"area": "@s1.total_area_m2"})["evidence_validity"]["value"] == 0
    assert not close(101.005, 100., .01)
    result = evidence_metrics({"stats": None, "poly": None}, {"stats": "reason:unavailable", "poly": "reason:unavailable"},
        {"stats": "scalar_dict", "poly": "polygon_iou"}, c.answer_ledger, [], [],
        expected_answer={"stats": {"a": 2, "b": 3}, "poly": {"type": "Polygon", "coordinates": []}})
    assert result["answerable_refusal_rate"] == {"numerator": 3, "denominator": 3, "value": 1}


def test_cached_bindings_and_micro_vs_question_average():
    gold = steps_of([{"call": "ras.area", "args": {"classes": [3], "pixel_size_m": .3}, "obs": {}}])
    p = step(2, "ras.area", {"classes": [3], "pixel_size_m": .8})
    p.args_resolved, p.bindings = None, {"pixel_size_m": .3}
    assert parameter_metrics(gold, [p], {}, {}, variant="resolved")["strict_par_acc"] == 1
    raw = parameter_metrics(gold, [p], {}, {}, variant="raw")
    assert raw["strict_par_acc"] == .5
    assert parameter_metrics(gold, [], {}, {}, variant="resolved")["exact_class_acc"]["value"] is None
    # Per-question ParAcc, but class/GSD/wiring aggregate their counts.
    metric = {"evidence_validity": {"numerator": 1, "denominator": 2},
              "evidence_completion": {"numerator": 0, "denominator": 2},
              "unsupported_assertion_rate": {"numerator": 0, "denominator": 2},
              "answerable_refusal_rate": {"numerator": 0, "denominator": 2}}
    row = {"raw": raw, "resolved": raw, "evidence": metric, "completed": True, "shadow_violations": {"P6": 1}}
    missing = copy.deepcopy(row)
    for variant in ("raw", "resolved"):
        missing[variant]["strict_par_acc"] = 0
        for key in ("exact_class_acc", "strict_gsd_acc", "upstream_wiring_acc"):
            missing[variant][key] = {"numerator": 0, "denominator": 0, "value": None}
    missing["completed"] = False
    result = aggregate([row, missing])
    assert result["raw"]["strict_par_acc"]["value"] == .25
    assert result["raw"]["exact_class_acc"]["value"] == 1
    assert result["completion_rate"]["value"] == .5
