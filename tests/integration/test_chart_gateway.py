"""Only declared field parameters bypass path heuristics after P1 validation."""

import json

import pytest

from ddagent.gateway.sessions import NewSession
from tests.helpers.chart_v2 import CASES, setup

pytestmark = pytest.mark.anyio


async def test_chart_nested_fields_empty_results_stubs_and_idempotency(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="chart", task_id="synthetic_0_task0", group="G3"))
    await c.bridge.start()
    try:
        for row in CASES:
            result = await c.executor.handle_call("tool_chart_data", {"session": state.session, **row["args"]})
            if row.get("stub"):
                assert result["status"] == "failed" and result["error"]["code"] == "E-06"
            else:
                assert result["status"] == "ok", result
                assert result["result"]["data"] == row["data"]
                assert result["result"]["kept_count"] == len(row["data"])
                assert result["result"]["value_field"] == row["args"]["value_field"]
            assert not result.get("artifacts")
        first = CASES[0]
        again = await c.executor.handle_call("tool_chart_data", {"session": state.session, **first["args"]})
        assert again["step"] == 0 and c.store.calls[state.session][-1].status == "REPLAYED"
        assert len((c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()) == len(CASES) + 1
        submitted = await c.executor.handle_call("task_submit_answer", {"session": state.session,
            "answer": {"area": 2.35}, "evidence": {"area": "@s0.data.north"}})
        assert submitted["result"]["verdict"] == "rejected"
        assert any(e.check == "A2" for e in c.store.submits[state.session][-1].events)
    finally:
        await c.bridge.stop()


@pytest.mark.parametrize("arg,value,code", [("value_field", "../secrets", "E-01"),
    ("value_field", "a..b", "E-01"), ("value_field", "https://example.com", "E-01"),
    ("value_field", "", "E-01"), ("label_field", "C:\\secret", "E-01"),
    ("label_template", "{item.__class__()}", "E-01"), ("label_template", "../{item.x}", "E-01"),
    ("values", [{"v": 1, "label": "C:\\secret.txt"}], "E-05"),
    ("fallback_label_prefix", "https://example.com", "E-05"),
    ("descending", 1, "E-01"), ("top_k", True, "E-01"), ("values", [2], "E-01")])
async def test_chart_does_not_exempt_other_raw_strings_or_wrong_native_types(gateway_case, arg, value, code):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="chart-invalid", task_id="synthetic_0_task0", group="G1"))
    result = await c.executor.handle_call("tool_chart_data", {"session": state.session,
        "values": [{"v": 1}], "value_field": "v", arg: value})
    assert result["status"] == "rejected" and result["error"]["code"] == code
    assert not c.store.calls[state.session][-1].executed


async def test_chart_nonfinite_output_is_durable_failure_and_echoes_are_exact(gateway_case):
    c = setup(gateway_case)
    state, _ = await c.store.create(NewSession(run_id="chart-overflow", task_id="synthetic_0_task0", group="G2"))
    await c.bridge.start()
    try:
        failed = await c.executor.handle_call("tool_chart_data", {"session": state.session,
            "values": [{"v": "NaN"}], "value_field": "v"})
        assert failed["status"] == "failed" and failed["error"]["code"] == "E-16"
        assert state.state == "open" and c.store.calls[state.session][-1].raw_output is None
        tool = c.contracts.tools["tool.chart_data"]
        raw = {"value_field": "other.field", "sort_by": "metrics.rank", "unknown": "C:/private.txt"}
        visible = c.executor.public_tool_result(tool, {"value_field": "v", "sort_by": "metrics.rank"}, raw, {})
        assert visible["value_field"] == "[redacted path]" and visible["unknown"] == "[redacted path]"
        assert visible["sort_by"] == "metrics.rank"
        def invalid_constant(token):
            raise ValueError(f"nonfinite JSON token: {token}")
        rows = [json.loads(line, parse_constant=invalid_constant) for line in
                (c.store.directory(state) / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        assert rows[0]["llm_raw_args"]["values"][0]["v"] == "NaN" and rows[0]["raw_output"] is None
    finally:
        await c.bridge.stop()


async def test_legacy_surface_still_rejects_chart(gateway_case):
    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="chart-legacy", task_id="synthetic_0_task0", group="G2"))
    result = await c.executor.handle_call("tool_chart_data", {"session": state.session, "values": [], "value_field": "v"})
    assert result["status"] == "rejected" and result["error"]["code"] == "E-01"
