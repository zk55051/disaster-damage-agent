"""Four templates through the real executor, plus the SDK MCP transport."""

import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import anyio
import httpx
import pytest
from starlette.applications import Starlette

from ddagent.agent.llm import LLMDeadline, LLMError, LLMResponse
from ddagent.agent.loop import RunnerConfig
from ddagent.agent.mcp_client import AdminClient, GatewayMCP
from ddagent.agent.scripted import ScriptedLLM
from ddagent.config import load_llm
from ddagent.gateway.admin import routes
from ddagent.pipelines.g0_fixed import run_g0_one
from ddagent.pipelines.g0_templates import G0Slots
from ddagent.schemas.replay import ReplayRecord

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


def options(root):
    return RunnerConfig(load_llm(ROOT / "configs/llm.example.yaml"), root / "runs_root")


@asynccontextmanager
async def local_clients(c, monkeypatch):
    for name, value in (("DDA_AGENT_TOKEN", "a"), ("DDA_ADMIN_TOKEN", "b"), ("DDA_SIGNING_SECRET", "c")):
        monkeypatch.setenv(name, value * 48)
    async def call(name, args):
        obs = await c.executor.handle_call(name, args)
        return obs, json.dumps(obs)
    async def list_tools():
        return []
    gw = SimpleNamespace(call=call, list_tools=list_tools, token="a" * 48)
    transport = httpx.ASGITransport(app=Starlette(routes=routes(c.store)))
    await c.bridge.start()
    try:
        async with AdminClient("http://127.0.0.1", "b" * 48, transport=transport) as admin:
            yield admin, gw
    finally:
        await c.bridge.stop()


def change(c, fields=None, sar=False, gsd=.3, pre_modality="optical"):
    manifest = c.paths.public_tasks / "dev/synthetic_0_task0.json"
    task = json.loads(manifest.read_text(encoding="utf-8"))
    if fields is not None:
        task["answer_fields"] = fields
    task["metadata"]["input_data"]["pre_image"].update(pixel_size_m=gsd, modality=pre_modality)
    if sar:
        task["metadata"]["input_data"]["post_image"]["modality"] = "sar"
        task["input_handles"]["@in.post_image.image_path"]["rel_path"] = "post_sar.tif"
    manifest.write_text(json.dumps(task), encoding="utf-8")


def replay(out):
    return ReplayRecord.model_validate_json((out.runner_dir.parent / "replay_record.json").read_text(encoding="utf-8"))


async def test_all_templates_declared_gsd_reuse_and_actual_evidence(gateway_case, monkeypatch):
    c = gateway_case
    count = {"template": "count", "classes": [3]}
    area = {"template": "area", "classes": [3]}
    fields = {"count": count, "area": area, "copy": count,
              "ratio": {"template": "ratio", "numerator": area, "denominator": area},
              "mixed": {"template": "ratio", "numerator": count, "denominator": area},
              "facilities": {"template": "facility_overlap", "classes": [3], "layer": "@in.osm.image_path"}}
    change(c, dict.fromkeys(fields, "scalar_continuous"), gsd=.5)
    llm = ScriptedLLM([LLMResponse(content=json.dumps({"fields": fields, "unsupported": []}),
                                   usage={"prompt_tokens": 17, "completion_tokens": 9})])
    async with local_clients(c, monkeypatch) as (admin, gw):
        out = await run_g0_one("synthetic_0_task0", "all", "dev", llm, gw, admin, options(c.paths.runs_root.parent))
    result = replay(out)
    assert out.reason == "done" and result.group == "G0" and result.profile == "base"
    assert result.final.submitted_by == "agent"
    answer = result.final.answer
    assert answer["count"] == answer["copy"] == 4
    assert answer["area"] == 256 and answer["ratio"] == 1 and answer["mixed"] == 4 / 256
    assert answer["facilities"] == 0
    calls = c.store.calls[out.session]
    assert sum(call.tool == "ras.vectorize" for call in calls) == 1
    assert sum(call.tool == "ras.area" for call in calls) == 1
    for field, ref in result.final.evidence.items():
        step, key = ref[2:].split(".", 1)
        source = next(call for call in calls if call.step_idx == int(step))
        assert source.raw_output[key] == answer[field]
    assert result.llm.prompt_tokens == 17 and result.llm.completion_tokens == 9
    assert len(llm.requests) == 1 and llm.requests[0]["tools"] == []


@pytest.mark.parametrize("bad", ["not JSON", '{"fields":{"area":{"template":"area","classes":[true]}},"unsupported":[]}'])
async def test_content_retry_same_prompt_and_null_reason(gateway_case, monkeypatch, bad):
    c = gateway_case
    llm = ScriptedLLM([bad, bad, "never"])
    async with local_clients(c, monkeypatch) as (admin, gw):
        out = await run_g0_one("synthetic_0_task0", "invalid", "dev", llm, gw, admin, options(c.paths.runs_root.parent))
    result = replay(out)
    assert len(llm.requests) == out.turns == 2 and llm.requests[0] == llm.requests[1]
    assert result.final.answer == {"area": None}
    assert result.final.evidence == {"area": "reason:slot_extraction_failed"}
    assert result.state == "closed" and result.close_reason == "done"
    assert not any(call.tool.startswith("seg.") for call in c.store.calls[out.session])


@pytest.mark.parametrize("sar,pre,expected", [(True, "optical", "seg.building_damage_opt_sar"),
                                            (False, "sar", None)])
async def test_modality_selection(gateway_case, monkeypatch, sar, pre, expected):
    c = gateway_case
    change(c, sar=sar, pre_modality=pre)
    llm = ScriptedLLM(['{"fields":{"area":{"template":"area","classes":[3]}},"unsupported":[]}'])
    async with local_clients(c, monkeypatch) as (admin, gw):
        out = await run_g0_one("synthetic_0_task0", "modality", "dev", llm, gw, admin, options(c.paths.runs_root.parent))
    calls = c.store.calls[out.session]
    assert [call.tool for call in calls if call.tool.startswith("seg.")] == ([expected] if expected else [])
    assert replay(out).final.answer["area"] == (pytest.approx(92.16) if expected else None)
    if not expected:
        assert replay(out).final.evidence["area"] == "reason:unsupported_modality"


@pytest.mark.parametrize("boundary", ["meta", "stat", "direct"])
async def test_absolute_tool_deadline_is_not_infra_retry(gateway_case, monkeypatch, boundary):
    c = gateway_case
    c.config.budgets.session_deadline_s = .4
    cfg = options(c.paths.runs_root.parent)
    cfg.llm.request_timeout_s = .01
    llm = ScriptedLLM([LLMResponse(content='{"fields":{"area":{"template":"area","classes":[3]}},"unsupported":[]}',
                                   usage={"prompt_tokens": 11, "completion_tokens": 7})])
    async with local_clients(c, monkeypatch) as (admin, gw):
        original = gw.call
        async def delayed(name, args):
            if boundary == "direct":
                raise LLMDeadline("deadline")
            if name == ("meta_inspect_scene" if boundary == "meta" else "ras_area"):
                await anyio.sleep(1)
            return await original(name, args)
        gw.call = delayed
        out = await run_g0_one("synthetic_0_task0", "deadline", "dev", llm, gw, admin, cfg)
    result = replay(out)
    assert out.reason == result.close_reason == "deadline" and result.state == "expired"
    assert len(llm.requests) == (1 if boundary == "stat" else 0)
    assert result.llm.prompt_tokens == (11 if boundary == "stat" else None)


async def test_http_own_timeout_remains_infrastructure(gateway_case, monkeypatch):
    c = gateway_case
    async with local_clients(c, monkeypatch) as (admin, gw):
        async def timed_out(*args):
            raise TimeoutError("synthetic transport timeout")
        gw.call = timed_out
        out = await run_g0_one("synthetic_0_task0", "transport", "dev", ScriptedLLM([]), gw, admin,
                              options(c.paths.runs_root.parent))
    assert out.reason == replay(out).state == "infra_aborted"


@pytest.mark.parametrize("code", ["http_400", "http_401"])
async def test_auth_content_errors_do_not_retry_slots(gateway_case, monkeypatch, code):
    c = gateway_case
    llm = ScriptedLLM([])
    async def complete(*args, **kwargs):
        llm.requests.append({})
        raise LLMError(code, attempts=1)
    llm.complete = complete
    async with local_clients(c, monkeypatch) as (admin, gw):
        out = await run_g0_one("synthetic_0_task0", "auth", "dev", llm, gw, admin, options(c.paths.runs_root.parent))
    assert len(llm.requests) == out.turns == 1 and out.reason == "aborted"
    assert replay(out).final is None


async def test_real_mcp_transport(gateway_process):
    g = gateway_process
    llm = ScriptedLLM(['{"fields":{"area":{"template":"area","classes":[3]}},"unsupported":[]}'])
    async with AdminClient(g.url, g.env["DDA_ADMIN_TOKEN"]) as admin:
        async with GatewayMCP(g.url + "/mcp", g.env["DDA_AGENT_TOKEN"]) as gw:
            out = await run_g0_one("synthetic_0_task0", "sdk", "dev", llm, gw, admin, options(g.root))
    assert out.state == "closed" and replay(out).final.answer["area"] == pytest.approx(92.16)


@pytest.mark.parametrize("value", [
    {"fields": {}, "unsupported": []},
    {"fields": {}, "unsupported": ["area", "area"]},
    {"fields": {"area": {"template": "area", "classes": [3]}}, "unsupported": ["area"]},
    {"fields": {"extra": {"template": "area", "classes": [3]}}, "unsupported": ["area"]},
    *[{"fields": {"area": {"template": "area", "classes": classes}}, "unsupported": []}
      for classes in ([], [True], [3.0], ["3"], [0], [4])],
    *[{"fields": {"area": {"template": "facility_overlap", "classes": [3], "layer": layer}}, "unsupported": []}
      for layer in ("@in.pre_image.image_path", "@s0.vector_path", "@in.unknown.path", "foo.geojson")],
])
async def test_strict_slot_contract(value):
    with pytest.raises(ValueError):
        G0Slots.parse(json.dumps(value), {"area": "scalar_continuous"}, {"@in.osm.path"})


async def test_duplicate_json_keys_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        G0Slots.parse('{"fields":{},"fields":{},"unsupported":["area"]}', {"area": "scalar_count"}, set())


async def test_failed_shared_statistic_is_not_retried(gateway_case, monkeypatch):
    c = gateway_case
    fields = {name: {"template": "area", "classes": [3]} for name in ("first", "second")}
    change(c, dict.fromkeys(fields, "scalar_continuous"))
    c.bridge.fault = {"ras.area": {"stub": "synthetic calculation failure"}}
    llm = ScriptedLLM([json.dumps({"fields": fields, "unsupported": []})])
    async with local_clients(c, monkeypatch) as (admin, gw):
        out = await run_g0_one("synthetic_0_task0", "statfailure", "dev", llm, gw, admin, options(c.paths.runs_root.parent))
    assert sum(call.tool == "ras.area" for call in c.store.calls[out.session]) == 1
    result = replay(out)
    assert result.final.answer == {"first": None, "second": None}
    assert set(result.final.evidence.values()) == {"reason:tool_failed"}
    assert result.state == "closed" and out.reason == "done"


async def test_gateway_infrastructure_state_sets_failure_outcome(gateway_case, monkeypatch):
    from ddagent.schemas.session import StateTransition
    from ddagent.timeutil import utc_now_iso
    c = gateway_case
    llm = ScriptedLLM(['{"fields":{"area":{"template":"area","classes":[3]}},"unsupported":[]}'])
    async with local_clients(c, monkeypatch) as (admin, gw):
        original = gw.call
        async def failed(name, args):
            if name == "ras_area":
                state = c.store.get(args["session"])
                state.state = "infra_aborted"
                state.state_history.append(StateTransition(state="infra_aborted", at=utc_now_iso(), reason="synthetic audit failure"))
                c.store.persist(state)
                return {"status": "failed", "error": {"code": "E-16"}}, "{}"
            return await original(name, args)
        gw.call = failed
        with pytest.raises(RuntimeError, match="finalization failed"):
            await run_g0_one("synthetic_0_task0", "gatewayfailure", "dev", llm, gw, admin, options(c.paths.runs_root.parent))
    directory = c.paths.runs_root / "gatewayfailure/synthetic_0_task0/a1"
    result = ReplayRecord.model_validate_json((directory / "replay_record.json").read_text(encoding="utf-8"))
    assert result.state == result.close_reason == "infra_aborted" and result.final is None
