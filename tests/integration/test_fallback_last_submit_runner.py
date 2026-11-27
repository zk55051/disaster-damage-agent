"""Last durable submission selection through real SDK/MCP and FakeBridge."""

import importlib.util
import json
import re
from pathlib import Path

import httpx
import pytest

from ddagent.agent.llm import LLMClient
from ddagent.agent.loop import RunnerConfig, run_one
from ddagent.agent.mcp_client import AdminClient, GatewayMCP
from ddagent.config import load_llm
from ddagent.hashing import canonical_json, sha256_text
from ddagent.timeutil import parse_iso

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("last_submit_openai", ROOT / "tests/helpers/openai_synthetic.py")
FAKE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FAKE)
pytestmark = pytest.mark.anyio


def token(payload):
    return re.search(r'"session": "(s-[0-9a-f]{16})"', payload["messages"][0]["content"])[1]


def tool(identifier, name, args):
    return {"id": identifier, "type": "function", "function": {
        "name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}


def completion(calls=None, *, content=None, length=False):
    body = FAKE.completion(content=content, tool_calls=calls)
    body["choices"][0]["message"]["reasoning_content"] = '<Answer>{"area":888}</Answer>'
    if length:
        body["choices"][0]["finish_reason"] = "length"
    return 200, body, {}


def invalid_attempt(kind, session):
    if kind == "invalid_json":
        return tool("bad-json", "task_submit_answer", "{")
    if kind == "wrong_session":
        return tool("bad-session", "task_submit_answer", {
            "session": "s-0000000000000000", "answer": {"area": 777}, "evidence": {}})
    if kind == "P1":
        return tool("bad-schema", "task_submit_answer", {"session": session, "answer": [], "evidence": {}})
    if kind == "S0":
        return tool("bad-path", "task_submit_answer", {
            "session": session, "answer": {"area": 777, "unsafe": "../synthetic-file"}, "evidence": {}})
    raise AssertionError("unknown synthetic failure")


async def run_sdk(gateway, group, actions, monkeypatch, *, run_id, llm_updates=None):
    monkeypatch.setenv("LAST_SUBMIT_SYNTHETIC_KEY", "fabricated-last-submit-key")
    with FAKE.serve(actions) as service:
        cfg = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={
            "base_url": service.url, "api_key_env": "LAST_SUBMIT_SYNTHETIC_KEY", "model": "synthetic",
            **(llm_updates or {})})
        async with LLMClient(cfg) as llm, AdminClient(gateway.url, gateway.env["DDA_ADMIN_TOKEN"]) as admin:
            async with GatewayMCP(gateway.url + "/mcp", gateway.env["DDA_AGENT_TOKEN"]) as gw:
                out = await run_one("synthetic_0_task0", group, run_id, "dev", llm, gw, admin,
                                    RunnerConfig(cfg, gateway.root / "runs_root"))
        requests = service.requests
    directory = out.runner_dir.parent
    replay = json.loads((directory / "replay_record.json").read_text(encoding="utf-8"))
    calls = [json.loads(line) for line in (directory / "calls.jsonl").read_text(encoding="utf-8").splitlines()] if (directory / "calls.jsonl").exists() else []
    submits = [json.loads(line) for line in (directory / "submits.jsonl").read_text(encoding="utf-8").splitlines()]
    return out, replay, calls, submits, requests


@pytest.mark.parametrize("last_invalid", ["none", "invalid_json", "wrong_session", "P1", "S0"])
async def test_last_durable_object_uses_normalized_source_not_rewrite_or_content(gateway_process, monkeypatch, last_invalid):
    expected_answer = {"area": 12.75, "last_only": "retain [redacted]", "nested": {"x": 4}}
    expected_evidence = {"area": "@s0.ratio", "note": {"slot": "@s998.other"}}

    def first(payload):
        session = token(payload)
        # JSON-container strings are normalized by the gateway. The ordinary
        # receipt rewrites area to 0.5 before rejecting its missing A2 chain.
        return completion([
            tool("ratio", "calc_div", {"session": session, "a": 1, "b": 2}),
            tool("earlier", "task_submit_answer", {"session": session,
                "answer": {"area": 71, "earlier_only": "must disappear"}, "evidence": {"area": "@s0.ratio"}}),
            tool("last", "task_submit_answer", {"session": session,
                "answer": json.dumps({**expected_answer, "last_only": "retain fabricated-last-submit-key"}),
                "evidence": json.dumps(expected_evidence)}),
        ])

    def second(payload):
        if last_invalid == "none":
            return completion(content='<Answer>{"area":999,"content_only":true}</Answer>', length=True)
        return completion([invalid_attempt(last_invalid, token(payload))])

    actions = [first, second]
    if last_invalid != "none":
        actions.append(lambda payload: completion(content='<Answer>{"area":999,"content_only":true}</Answer>', length=True))
    out, replay, calls, submits, requests = await run_sdk(gateway_process, "G3", actions, monkeypatch, run_id="last-durable")
    assert out.state == "closed" and out.reason == "done" and len(requests) == len(actions)
    assert replay["final"]["answer"] == expected_answer
    assert replay["final"]["evidence"] == expected_evidence
    assert replay["final"]["submitted_by"] == "fallback" and replay["final"]["verdict"] == "accepted_unverified"
    assert [s["verdict"] for s in submits] == ["rejected", "rejected", "accepted_unverified"]
    assert submits[1]["answer"]["area"] == .5 and submits[1]["rewritten"]["area"]["from"] == 12.75
    source = next(c for c in calls if c["call_id"] == "c-0002")
    assert source["llm_raw_args"] == {"answer": expected_answer, "evidence": expected_evidence}
    selection = json.loads((out.runner_dir / "fallback_selection.json").read_text(encoding="utf-8"))
    assert selection == {
        "strategy": "fallback_from_last_submit", "source_call_id": "c-0002", "source_submit_seq": 1,
        "answer_sha256": sha256_text(canonical_json(expected_answer)),
        "evidence_sha256": sha256_text(canonical_json(expected_evidence)), "forced_unverified": True,
    }
    assert all(s["retries_left_after"] == 0 for s in submits[1:])
    if last_invalid in {"P1", "S0"}:
        assert calls[-1]["status"] == "REJECTED" and calls[-1]["call_id"] == "c-0003"
    assert requests[-1]["messages"][-1]["role"] in {"tool", "assistant"}
    for path in out.runner_dir.iterdir():
        assert "fabricated-last-submit-key" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("group", ["G1", "G2", "G3"])
async def test_accepted_agent_submission_is_preserved_without_fallback(gateway_process, monkeypatch, group):
    def first(payload):
        session = token(payload)
        return completion([
            tool("accepted", "task_submit_answer", {"session": session, "answer": {"area": None},
                                                     "evidence": {"area": "reason:synthetic unavailable"}}),
            tool("after", "calc_div", {"session": session, "a": 1, "b": 2}),
        ])
    out, replay, calls, submits, requests = await run_sdk(gateway_process, group, [first], monkeypatch, run_id="preserve-agent")
    assert len(requests) == 1 and out.turns == 1
    assert replay["final"]["submitted_by"] == "agent" and replay["final"]["verdict"] == "accepted"
    assert len(submits) == 1 and calls[-1]["error"]["code"] == "E-11"
    assert not (out.runner_dir / "fallback_selection.json").exists()
    assert not (out.runner_dir.parent / "fallback.json").exists()


@pytest.mark.parametrize("group", ["G1", "G2", "G3"])
async def test_without_durable_submit_all_groups_keep_content_fallback(gateway_process, monkeypatch, group):
    def first(payload):
        session = token(payload)
        return completion([invalid_attempt(kind, session) for kind in ("invalid_json", "wrong_session", "P1", "S0")])
    actions = [first, lambda payload: completion(content='<Answer>{"area":7}</Answer>', length=True)]
    out, replay, calls, submits, requests = await run_sdk(gateway_process, group, actions, monkeypatch, run_id="content-only")
    assert len(requests) == 2 and out.turns == 2
    assert replay["final"]["answer"] == {"area": 7} and replay["final"]["submitted_by"] == "fallback"
    assert len(submits) == 1 and submits[0]["submitted_by"] == "fallback"
    assert all(c["status"] == "REJECTED" for c in calls)
    assert not (out.runner_dir / "fallback_selection.json").exists()
    assert json.loads((out.runner_dir.parent / "fallback.json").read_text(encoding="utf-8"))["raw_text"] == '<Answer>{"area":7}</Answer>'


async def test_reasoning_answer_is_not_a_content_fallback(gateway_process, monkeypatch):
    out, replay, _, submits, requests = await run_sdk(gateway_process, "G3", [completion(content=None, length=True)],
        monkeypatch, run_id="reasoning-only", llm_updates={
            "max_tokens": 65536, "extra_body": {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}})
    assert len(requests) == 1 and out.turns == 1 and replay["final"]["answer"] == {}
    # Inspect the HTTP body captured after the installed OpenAI SDK serialized
    # this actual request, not only a configuration object or mocked client.
    assert requests[0]["max_tokens"] == 65536
    assert requests[0]["thinking"] == {"type": "enabled"} and requests[0]["reasoning_effort"] == "high"
    assert replay["llm"]["max_tokens"] == 65536
    session = json.loads((out.runner_dir.parent / "session.json").read_text(encoding="utf-8"))
    assert (parse_iso(session["deadline_at"]) - parse_iso(session["created_at"])).total_seconds() == 720
    original = load_llm(ROOT / "configs/llm.example.yaml")
    assert (original.max_llm_turns, original.request_timeout_s, original.max_retries,
            original.retry_backoff_s, original.max_retry_after_s) == (25, 120, 3, [2, 4, 8], 30)
    assert out.usage["turns"] == 1  # finish_reason=length never starts a continuation.
    assert len(submits) == 1 and submits[0]["submitted_by"] == "fallback"
    assert not (out.runner_dir / "fallback_selection.json").exists()


async def test_admin_client_old_payload_and_source_only_strategy_compatibility():
    captured = []

    async def receive(request):
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"verdict": "accepted_unverified"})

    async with AdminClient("http://synthetic", "fabricated", transport=httpx.MockTransport(receive)) as admin:
        await admin.fallback_submit("s-0123456789abcdef", answer={"area": 7}, raw_text="original", evidence={"area": "@s0.ratio"})
        await admin.fallback_submit("s-0123456789abcdef", strategy="fallback_from_last_submit", source_call_id="c-0002")
    assert captured == [
        {"answer": {"area": 7}, "raw_text": "original", "evidence": {"area": "@s0.ratio"}},
        {"strategy": "fallback_from_last_submit", "source_call_id": "c-0002"},
    ]
