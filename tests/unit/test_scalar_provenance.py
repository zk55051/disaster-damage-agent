"""Explicit scalar chains reject guessed, forged and incorrectly scoped sources."""

import copy
from dataclasses import replace

import pytest

from ddagent.contracts.merge import load_overrides
from ddagent.eval.strict import evidence_metrics
from ddagent.guards.answer import check_answer, has_required_chain
from ddagent.guards.scalars import resolve_scalars, scalar_source
from ddagent.schemas.tool_contracts import Overrides
from tests.helpers.cpu_v2 import contracts
from tests.helpers.scalar_flow import CASES, OVERRIDES
from tests.unit.test_answer_guard import answer_case as answer_case


@pytest.fixture
def flow_case(answer_case):
    c = answer_case
    c.contracts = contracts(OVERRIDES)
    c.answer_ledger = replace(c.answer_ledger, tools=c.contracts.tools,
                             public_metadata={"scalar_constants": copy.deepcopy(CASES["scalar_constants"])})
    def append(tool, args, output):
        step = len(c.calls)
        call = c.make_call(step, tool, args, output)
        call.resolved_args, call.bindings = resolve_scalars(c.contracts.tools[tool], args, c.contracts.tools,
            c.calls, c.answer_ledger.scope, step, c.answer_ledger.public_metadata)
        c.calls.append(call)
        return call
    c.append = append
    return c


@pytest.mark.parametrize("tool,key", [("calc.add", "sum"), ("calc.mul", "product"),
    ("calc.sub", "difference"), ("calc.diff", "diff"), ("calc.div", "ratio")])
def test_explicit_binary_sources_and_derived_fields(flow_case, tool, key):
    c = flow_case
    call = c.append(tool, {"a": "@s1.total_area_m2", "b": "@s1.count"}, {key: 2.5, "a": 10., "b": 4})
    assert has_required_chain(call, c.answer_ledger, c.calls)
    assert not check_answer({"x": 2.5}, {"x": f"@s2.{key}"}, {"x": "scalar_numeric"}, c.answer_ledger, c.calls).violations
    assert check_answer({"x": 10.}, {"x": "@s2.a"}, {"x": "scalar_numeric"}, c.answer_ledger, c.calls).violations[0].check == "A2"
    assert evidence_metrics({"x": 10.}, {"x": "@s2.a"}, {"x": "scalar_numeric"},
                            c.answer_ledger, c.calls, [])["evidence_completion"]["value"] == 0.


def test_volume_trips_multilevel_public_roles_and_zero_comparison(flow_case):
    c = flow_case
    volume = c.append("calc.volume", {"area_m2": "@s1.total_area_m2", "depth_m": "@public.depth"}, {"volume_m3": 12.5})
    trips = c.append("logi.truck_trips", {"volume_m3": "@s2.volume_m3", "capacity_m3": "@public.capacity"}, {"trips_required": 4})
    comparison = c.append("calc.greater_than", {"a": "@s3.trips_required", "b": "@public.limit"}, {"value": 0, "result": False})
    for call in (volume, trips, comparison):
        assert has_required_chain(call, c.answer_ledger, c.calls)
    assert not check_answer({"x": 0}, {"x": "@s4.value"}, {"x": "scalar_count"}, c.answer_ledger, c.calls).violations


@pytest.mark.parametrize("fault", ["literal", "equal_number", "scope", "failed", "future", "missing_binding",
    "forged_binding", "forged_resolved", "role", "constant_value", "constant_bool", "negative_depth", "classes", "cycle"])
def test_scalar_chain_refuses_invalid_provenance(flow_case, fault):
    c = flow_case
    call = c.append("calc.volume", {"area_m2": "@s1.total_area_m2", "depth_m": "@public.depth"}, {"volume_m3": 12.5})
    if fault in {"literal", "equal_number"}:
        call.llm_raw_args["area_m2"] = 10.
    elif fault == "scope":
        c.calls[1].scope = c.calls[1].scope.model_copy(update={"session": "s-1111111111111111"})
    elif fault == "failed":
        c.calls[1].status = "FAILED"
    elif fault == "future":
        c.calls[1].step_idx = 3
    elif fault == "missing_binding":
        call.bindings = []
    elif fault == "forged_binding":
        call.bindings[0].bound_value = 999
    elif fault == "forged_resolved":
        call.resolved_args["area_m2"] = 999
    elif fault in {"role", "constant_value", "constant_bool", "negative_depth"}:
        entry = c.answer_ledger.public_metadata["scalar_constants"]["depth"]
        entry["role" if fault == "role" else "value"] = {"role": "capacity_m3", "constant_value": 9,
            "constant_bool": True, "negative_depth": -1.25}[fault]
    elif fault == "classes":
        c.calls[1].llm_raw_args["classes"] = []
    else:
        call.llm_raw_args["area_m2"] = "@s2.volume_m3"
    assert not has_required_chain(call, c.answer_ledger, c.calls)


@pytest.mark.parametrize("source", CASES["invalid_sources"])
def test_unavailable_or_undeclared_source_is_not_resolved(flow_case, source):
    c = flow_case
    with pytest.raises(ValueError):
        scalar_source(source, "evidence", c.contracts.tools, c.calls, c.answer_ledger.scope, 2, c.answer_ledger.public_metadata)


def test_evidence_quantity_cannot_be_substituted_by_a_count_or_area(flow_case):
    c = flow_case
    for expression, role in [("@s1.count", "area_m2"), ("@s1.total_area_m2", "volume_m3")]:
        with pytest.raises(ValueError):
            scalar_source(expression, role, c.contracts.tools, c.calls, c.answer_ledger.scope, 2, c.answer_ledger.public_metadata)


def test_repeated_predecessors_have_bounded_validation_work_and_no_stale_cache(flow_case, monkeypatch):
    from ddagent.guards import answer as module

    c = flow_case
    ref, value = "@s1.count", 4
    for _ in range(40):
        call = c.append("calc.add", {"a": ref, "b": ref}, {"sum": value * 2})
        ref, value = f"@s{call.step_idx}.sum", value * 2
    original = module.scalar_source
    work = []
    def counted(*args, **kwargs):
        work.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(module, "scalar_source", counted)
    assert has_required_chain(call, c.answer_ledger, c.calls)
    assert len(work) <= 4 * len(c.calls)
    c.calls[1].status = "FAILED"
    assert not has_required_chain(call, c.answer_ledger, c.calls)


@pytest.mark.parametrize("mutate", ["v1", "missing_input", "non_numeric", "no_evidence", "unknown_output"])
def test_flow_contract_rejects_incomplete_or_unversioned_rules(mutate):
    raw = load_overrides(OVERRIDES).model_dump(mode="json")
    flow = raw["tools"]["calc.volume"]["scalar_flow"]
    if mutate == "v1":
        raw["version"] = 1
        raw.pop("dora_tool_limit")
        raw["initial_whitelist"] = raw["initial_whitelist"][:8]
    elif mutate == "missing_input":
        del flow["inputs"]["depth_m"]
    elif mutate == "non_numeric":
        raw["tools"]["ras.area"]["scalar_flow"] = flow
    elif mutate == "no_evidence":
        flow["inputs"]["area_m2"] = "depth_m"
    else:
        flow["outputs"] = ["missing"]
    if mutate == "v1":
        with pytest.raises(ValueError):
            Overrides.model_validate(raw)
    else:
        from ddagent.contracts.extract import extract_dora
        from ddagent.contracts.merge import merge_contracts
        from tests.helpers.cpu_v2 import ROOT
        with pytest.raises(ValueError, match="scalar_flow"):
            merge_contracts(extract_dora(ROOT / "third_party/DORA"), Overrides.model_validate(raw))
