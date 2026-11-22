"""Pure answer guards: raw receipts, typed numbers, provenance and A3."""

import copy
import json
from pathlib import Path

import pytest

from ddagent.gateway.evidence import scope_of
from ddagent.guards.answer import AnswerLedger, check_answer, decide_answer, rewritten_answer
from ddagent.schemas.calls import ToolCallRecord


@pytest.fixture
def answer_case(pre_case):
    c = pre_case
    sample = json.loads((Path(__file__).parents[1] / "fixtures/contracts.json").read_text(encoding="utf-8"))
    template = ToolCallRecord.model_validate(sample["ToolCallRecord"])
    scope = scope_of(c.state)
    def call(step, tool, args, output, handles=()):
        return template.model_copy(deep=True, update={"call_id": f"c-{step:04d}", "step_idx": step,
            "tool": tool, "scope": scope, "status": "SUCCEEDED", "executed": False,
            "resolved_args": None, "llm_raw_args": args, "raw_output": output,
            "bindings": [], "outputs": list(handles), "observation": {"result": {"area_m2": 999}}})
    seg = call(0, "seg.building_damage", {"pre_image_path": c.pre.handle, "post_image_path": c.post.handle},
               {"mask_path": c.mask.path}, [c.mask.handle])
    stat = call(1, "ras.vectorize", {"mask_path": c.mask.handle, "classes": [3], "pixel_size_m": .3},
                {"count": 4, "total_area_m2": 10.0, "polygons": [{"area_m2": 10.0}]}, [c.vector.handle])
    c.calls, c.make_call = [seg, stat], call
    c.answer_ledger = AnswerLedger(c.registry, c.contracts.tools, scope)
    return c


def check(c, answer=None, refs=None, fields=None):
    return check_answer(answer if answer is not None else {"area": 10.}, refs,
                        fields or {"area": "scalar_continuous"}, c.answer_ledger, c.calls)


@pytest.mark.parametrize("refs", [None, {}, {"area": "@s9.area"}, {"area": "@s1.missing"},
                                    {"area": "@s1.polygons.5.area_m2"}])
def test_missing_or_invalid_ref(answer_case, refs):
    assert check(answer_case, refs=refs).violations[0].code == "E-12"


@pytest.mark.parametrize("status", ["FAILED", "REJECTED", "REPLAYED"])
def test_only_succeeded_raw_output(answer_case, status):
    c = answer_case
    c.calls[1].status = status
    assert check(c, refs={"area": "@s1.total_area_m2"}).violations[0].code == "E-12"


def test_raw_output_rewrite_cache_and_purity(answer_case):
    c = answer_case
    original = copy.deepcopy(c.calls)
    result = check(c, answer={"area": 999}, refs={"area": "@s1.total_area_m2"})
    assert not result.violations and result.rewrites["area"]["to"] == 10.
    assert rewritten_answer({"area": 999}, result.rewrites) == {"area": 10.}
    assert c.calls == original and not c.calls[0].executed and c.calls[0].resolved_args is None
    assert not check(c, refs={"area": "@s1.polygons.0.area_m2"}).violations


@pytest.mark.parametrize("value", [True, "10", [], float("nan"), float("inf")])
def test_bad_numeric_types(answer_case, value):
    assert check(answer_case, {"area": value}, {"area": "@s1.total_area_m2"}).violations


@pytest.mark.parametrize("ref,valid", [("reason:missing input", True), ("reason:", False),
                                      ("@s1.count", False), (None, False)])
def test_null_requires_nonempty_reason(answer_case, ref, valid):
    assert bool(check(answer_case, {"area": None}, {"area": ref}).violations) is not valid


def test_dict_independent_keys_and_tolerances(answer_case):
    c = answer_case
    result = check(c, {"areas": {"a": 10., "b": 20., "c": None}},
                   {"areas": {"a": "@s1.total_area_m2", "b": "@s1.total_area_m2", "c": "reason:no data"}},
                   {"areas": "scalar_dict"})
    assert not result.violations and set(result.rewrites) == {"areas.b"}
    assert rewritten_answer({"areas": {"a": 10., "b": 20., "c": None}}, result.rewrites)["areas"]["b"] == 10.
    assert not check(c, {"area": 10.009}, {"area": "@s1.total_area_m2"}).rewrites
    assert check(c, {"area": 10.02}, {"area": "@s1.total_area_m2"}).rewrites
    assert check(c, {"n": 5}, {"n": "@s1.count"}, {"n": "scalar_count"}).rewrites
    c.calls[1].raw_output["total_area_m2"] = 0.
    assert not check(c, {"area": 1e-10}, {"area": "@s1.total_area_m2"}).rewrites


@pytest.mark.parametrize("fault", ["perception", "classes", "empty_classes", "scope", "missing_handle"])
def test_missing_chain(answer_case, fault):
    c = answer_case
    if fault == "perception":
        c.calls[0].status = "FAILED"
    elif fault == "classes":
        c.calls[1].llm_raw_args.pop("classes")
    elif fault == "empty_classes":
        c.calls[1].llm_raw_args["classes"] = []
    elif fault == "scope":
        c.calls[0].scope = c.calls[0].scope.model_copy(update={"session": "s-0000000000000000"})
    else:
        c.registry.artifacts.pop(c.mask.handle)
    assert check(c, refs={"area": "@s1.total_area_m2"}).violations[0].code == "E-17"


def test_div_literal_lookup_same_session_only(answer_case):
    c = answer_case
    div = c.make_call(2, "calc.div", {"a": 10., "b": 4}, {"ratio": 2.5})
    c.calls.append(div)
    assert not check(c, {"area": 2.5}, {"area": "@s2.ratio"}).violations
    div.llm_raw_args["b"] = 3
    assert check(c, {"area": 2.5}, {"area": "@s2.ratio"}).violations[0].code == "E-17"
    div.llm_raw_args["b"] = 4
    c.calls[1].scope = c.calls[1].scope.model_copy(update={"session": "s-0000000000000000"})
    assert check(c, {"area": 2.5}, {"area": "@s2.ratio"}).violations[0].code == "E-17"


def test_a3_retries_and_shadow(answer_case):
    result = check(answer_case)
    assert decide_answer(result, 2) == ("rejected", 1)
    assert decide_answer(result, 1) == ("rejected", 0)
    assert decide_answer(result, 0) == ("accepted_unverified", 0)
    assert decide_answer(result, 2, "shadow") == ("accepted", 2)


def test_facility_requires_both_damage_and_original_vector(answer_case):
    c = answer_case
    intersect = c.make_call(2, "vec.intersect", {"vector_a_path": c.vector.handle, "vector_b_path": c.osm.handle},
                            {"intersection_count": 2})
    c.calls.append(intersect)
    result = check(c, {"n": 2}, {"n": "@s2.intersection_count"}, {"n": "scalar_count"})
    assert not result.violations
    c.osm.role = "other"
    assert check(c, {"n": 2}, {"n": "@s2.intersection_count"}, {"n": "scalar_count"}).violations[0].code == "E-17"


def test_oversized_integer_is_rejected_without_exception(answer_case):
    assert check(answer_case, {"area": 10 ** 400}, {"area": "@s1.total_area_m2"}).violations
