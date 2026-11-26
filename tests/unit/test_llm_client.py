"""Actual installed SDK requests against a local Starlette service."""

import importlib.util
import time
from pathlib import Path

import httpx
import pytest
from openai import APIConnectionError, APITimeoutError

from ddagent.agent.llm import LLMClient, LLMDeadline, LLMError, LLMRetryExhausted
from ddagent.config import load_llm

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("fake_openai", ROOT / "tests/helpers/openai_synthetic.py")
fake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fake)
pytestmark = pytest.mark.anyio
MESSAGES = [{"role": "user", "content": "synthetic"}]
TOOLS = [{"type": "function", "function": {"name": "calc_div", "parameters": {"type": "object"}}}]


def config(url):
    return load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={
        "model": "synthetic", "base_url": url, "api_key_env": "SYNTHETIC_KEY"})


@pytest.mark.parametrize("parallel", [False, True])
async def test_actual_request_normal_tools_usage(monkeypatch, parallel):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    calls = [{"id": "one", "type": "function", "function": {"name": "calc_div", "arguments": '{"a":1,"b":2}'}}]
    with fake.serve([(200, fake.completion(content=None, tool_calls=calls), {})]) as server:
        cfg = config(server.url).model_copy(update={"send_parallel_tool_calls": parallel, "extra_body": {"synthetic_vendor": 42}})
        async with LLMClient(cfg) as client:
            assert client.client.max_retries == 0
            result = await client.complete(MESSAGES, TOOLS)
        assert result.tool_calls[0].id == "one" and result.tool_calls[0].arguments_json == '{"a":1,"b":2}'
        assert result.usage["prompt_tokens"] == 17 and result.latency_s >= 0
        request = server.requests[0]
        assert request["model"] == "synthetic" and request["messages"] == MESSAGES
        assert request["temperature"] == .1 and request["max_tokens"] == 4096 and request["tool_choice"] == "auto"
        assert request["synthetic_vendor"] == 42 and request["tools"] == TOOLS
        assert ("parallel_tool_calls" in request) is parallel
        if parallel:
            assert request["parallel_tool_calls"] is False


@pytest.mark.parametrize("reasoning", [None, "", "  synthetic reasoning\n保留换行  "])
async def test_sdk_retains_optional_reasoning_content(monkeypatch, reasoning):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    body = fake.completion()
    body["choices"][0]["message"]["reasoning_content"] = reasoning
    with fake.serve([(200, body, {})]) as server:
        async with LLMClient(config(server.url)) as client:
            result = await client.complete(MESSAGES, TOOLS)
    assert result.reasoning_content == reasoning
    assert result.content == "synthetic answer" and result.usage["completion_tokens"] == 9
    assert len(server.requests) == 1


@pytest.mark.parametrize("reasoning", [42, [], {"secret": "fabricated-test-key"}])
async def test_malformed_reasoning_is_safe_nonretrying_error(monkeypatch, reasoning):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    body = fake.completion()
    body["choices"][0]["message"]["reasoning_content"] = reasoning
    with fake.serve([(200, body, {})]) as server:
        async with LLMClient(config(server.url)) as client:
            with pytest.raises(LLMError) as caught:
                await client.complete(MESSAGES, TOOLS)
    assert len(server.requests) == 1 and caught.value.attempts == 1
    assert caught.value.code == "invalid_reasoning_content"
    assert "fabricated-test-key" not in str(caught.value)


@pytest.mark.parametrize("statuses,header,delays", [
    ([429, 200], "1000", [30]), ([429, 200], "3", [3]),
    ([429, 200], "invalid", [2]), ([500, 503, 502, 200], None, [2, 4, 8]),
])
async def test_retry_policy(monkeypatch, statuses, header, delays):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    actions = [(code, fake.completion() if code == 200 else {"error": {"message": "synthetic"}},
                {"Retry-After": header} if header else {}) for code in statuses]
    with fake.serve(actions) as server:
        async with LLMClient(config(server.url)) as client:
            slept = []
            async def sleep(delay):
                slept.append(delay)
            client._sleep = sleep
            result = await client.complete(MESSAGES, TOOLS)
        assert slept == delays and len(server.requests) == len(statuses)
        assert result.attempts == len(statuses) and result.usage["completion_tokens"] == 9


@pytest.mark.parametrize("status,attempts,error", [(400, 1, LLMError), (401, 1, LLMError),
                                                  (429, 4, LLMRetryExhausted), (500, 4, LLMRetryExhausted)])
async def test_errors_are_bounded_and_safe(monkeypatch, status, attempts, error):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    with fake.serve([(status, {"error": {"message": "fabricated-test-key"}}, {})] * 4) as server:
        async with LLMClient(config(server.url)) as client:
            async def sleep(_):
                pass
            client._sleep = sleep
            with pytest.raises(error) as caught:
                await client.complete(MESSAGES, TOOLS)
        assert len(server.requests) == attempts and caught.value.attempts == attempts
        assert "fabricated-test-key" not in str(caught.value)


@pytest.mark.parametrize("error", [APIConnectionError, APITimeoutError])
async def test_connection_and_timeout_retry(monkeypatch, error):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    async with LLMClient(config("http://127.0.0.1:1/v1")) as client:
        attempts, delays = [], []
        async def fail(**kwargs):
            attempts.append(kwargs)
            raise error(request=httpx.Request("POST", "http://synthetic"))
        async def sleep(delay):
            delays.append(delay)
        monkeypatch.setattr(client.client.chat.completions, "create", fail)
        client._sleep = sleep
        with pytest.raises(LLMRetryExhausted):
            await client.complete(MESSAGES, TOOLS)
        assert len(attempts) == 4 and delays == [2, 4, 8]


async def test_deadline_includes_retry_and_omitted_usage(monkeypatch):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    with fake.serve([(500, {}, {}), (200, fake.completion(usage=False), {})]) as server:
        async with LLMClient(config(server.url).model_copy(update={"request_timeout_s": .05})) as client:
            with pytest.raises(LLMDeadline):
                await client.complete(MESSAGES, TOOLS, deadline=time.monotonic() + .5)
            assert len(server.requests) == 1  # no retry fits after the 2 s backoff
            result = await client.complete(MESSAGES, TOOLS)
            assert result.usage is None
    async with LLMClient(config("http://127.0.0.1:1/v1")) as client:
        with pytest.raises(LLMDeadline) as caught:
            await client.complete(MESSAGES, TOOLS, deadline=time.monotonic() + 119)
        assert caught.value.attempts == 0



async def test_elapsed_backoff_reduces_next_request_budget(monkeypatch):
    from types import SimpleNamespace

    import ddagent.agent.llm as module
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    now = [100.]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    with fake.serve([(500, {}, {})] * 3) as server:
        async with LLMClient(config(server.url)) as client:
            delays = []
            async def sleep(delay):
                delays.append(delay)
                now[0] += delay
            client._sleep = sleep
            # First request has 123 s. Backoff 2 leaves 121; the next 4 s
            # would leave 117, so no third HTTP request may be attempted.
            with pytest.raises(LLMDeadline) as caught:
                await client.complete(MESSAGES, TOOLS, deadline=223.)
        assert delays == [2] and len(server.requests) == 2
        assert caught.value.attempts == 2 and caught.value.latency_s == 2


async def test_real_http_timeout_is_bounded(monkeypatch):
    monkeypatch.setenv("SYNTHETIC_KEY", "fabricated-test-key")
    with fake.serve([(200, fake.completion(), {}, .2)] * 4) as server:
        async with LLMClient(config(server.url).model_copy(update={"request_timeout_s": .05})) as client:
            delays = []
            async def sleep(delay):
                delays.append(delay)
            client._sleep = sleep
            with pytest.raises(LLMRetryExhausted) as caught:
                await client.complete(MESSAGES, TOOLS)
        assert caught.value.attempts == 4 and delays == [2, 4, 8]
        assert all(error == "timeout" for error in caught.value.errors)
        assert 1 <= len(server.requests) <= 4
