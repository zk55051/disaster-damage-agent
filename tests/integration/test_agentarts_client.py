"""Synthetic Starlette over loopback plus deterministic byte/failure transports."""

import json
import socket
import threading
import time
from dataclasses import asdict
from pathlib import Path

import anyio
import httpx
import pytest
import uvicorn
import yaml
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from ddagent.agentarts.client import AgentArtsClient, AgentArtsError
from ddagent.config import AgentArtsConfig, ConfigError, load_agentarts

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


def configuration(endpoint="http://127.0.0.1/fake", mode="json", **updates):
    cfg = yaml.safe_load((ROOT / "configs/agentarts.example.yaml").read_text(encoding="utf-8"))
    cfg.update(endpoint=endpoint, headers={"Authorization": "Bearer ${DDA_TEST_AA_TOKEN}",
        "Content-Type": "application/json"},
        body_template='{"question": {{ message | tojson }}, "conversation": {{ conversation_id | tojson }}}')
    cfg["response"].update(mode=mode, text_path="$.result.answer", conversation_id_path="$.meta.session", trace_id_path="$.meta.trace")
    cfg["response"]["sse"].update(text_field="$.delta.text", done_marker="[DONE]")
    cfg.update(updates)
    return AgentArtsConfig.model_validate(cfg)


def events(secret=""):
    return (': heartbeat\r\n\r\nid: 1\r\nevent: delta\r\ndata: {"delta":\r\n'
            'data: {"text":"灾后🌧"},"meta":{"session":"会话","trace":"trace-1"}}\r\n\r\n'
            f'data: {{"meta":{{"trace":"trace-1"}},"echo":"{secret}"}}\n\n'
            'data: {"delta":{"text":"\\n第二行"}}\n\ndata: [DONE]\n\n').encode()


@pytest.fixture
def local_api(monkeypatch):
    secret = "fake-aa-secret-7294"
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", secret)
    received = []
    async def endpoint(request):
        received.append({"path": request.url.path, "method": request.method,
                         "headers": dict(request.headers), "body": await request.json()})
        if request.url.path == "/json":
            return JSONResponse({"result": {"answer": received[-1]["body"]["question"]},
                "meta": {"session": "会话", "trace": "trace-1"}, "echo": secret,
                "Authorization": secret}, headers={"X-API-Key": secret, "Set-Cookie": secret})
        async def stream():
            if request.url.path == "/slow":
                # Let the loopback client reach the response body before it times out.
                await anyio.sleep(5)
            data = events(secret)
            if request.url.path == "/incomplete":
                data = data.replace(b"data: [DONE]\n\n", b"")
            for i in range(0, len(data), 2):
                yield data[i:i + 2]
                await anyio.sleep(.0001)
        return StreamingResponse(stream(), media_type="text/event-stream")
    app = Starlette(routes=[Route(path, endpoint, methods=["POST", "PUT"])
                            for path in ("/json", "/sse", "/incomplete", "/slow")])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.01)
            assert server.started
            yield f"http://127.0.0.1:{sock.getsockname()[1]}", received, secret
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive()


async def test_json_roundtrip_template_unicode_null_headers_and_redaction(local_api, caplog):
    url, received, secret = local_api
    cfg = configuration(url + "/json", method="PUT")
    original = cfg.model_dump()
    message = '引号 "quoted"\n换行 🌧 <script>'
    client = AgentArtsClient(cfg)
    response = await client.send(message)
    assert received[0]["method"] == "PUT"
    assert received[0]["headers"]["authorization"] == "Bearer " + secret
    assert received[0]["body"] == {"question": message, "conversation": None}
    assert response.text == message and response.conversation_id == "会话" and response.trace_id == "trace-1"
    assert response.http_status == 200 and response.latency_s > 0 and response.raw["complete"]
    assert secret not in json.dumps(asdict(response), ensure_ascii=False) + caplog.text
    assert "set-cookie" not in response.raw["headers"] and "x-api-key" not in response.raw["headers"]
    assert "Authorization" not in response.raw["body"]
    await client.send("continue", '会话"\n2')
    assert received[1]["body"]["conversation"] == '会话"\n2'
    assert cfg.model_dump() == original and secret not in json.dumps(original)


async def test_actual_loopback_sse_multiline_done_metadata_and_incomplete(local_api):
    url, received, secret = local_api
    result = await AgentArtsClient(configuration(url + "/sse", "sse")).send("fake")
    assert result.text == "灾后🌧\n第二行" and result.trace_id == "trace-1" and result.conversation_id == "会话"
    assert result.raw["complete"] and len(result.raw["events"]) == 3
    assert secret not in json.dumps(asdict(result), ensure_ascii=False)
    assert received[-1]["headers"]["accept"] == "text/event-stream"
    with pytest.raises(AgentArtsError) as error:
        await AgentArtsClient(configuration(url + "/incomplete", "sse")).send("fake")
    assert error.value.code == "incomplete_sse" and error.value.attempts == 1 and not error.value.raw["complete"]


async def test_read_timeout_after_real_request_never_retries(local_api):
    url, received, secret = local_api
    transport = httpx.AsyncHTTPTransport()
    with pytest.raises(AgentArtsError) as error:
        await AgentArtsClient(configuration(url + "/slow", "sse", timeout_s=1),
                              transport=transport).send("fake")
    assert error.value.code == "timeout" and error.value.attempts == 1
    assert len(received) == 1 and not error.value.raw["complete"]
    assert secret not in str(error.value) + repr(error.value.raw)


class Bytes(httpx.AsyncByteStream):
    def __init__(self, data, error=None):
        self.data, self.error, self.closed = data, error, False
    async def __aiter__(self):
        for byte in self.data:  # every multibyte codepoint split across chunks
            yield bytes([byte])
        if self.error:
            raise self.error
    async def aclose(self):
        self.closed = True


async def test_fragmented_utf8_and_done_does_not_consume_following_broken_stream(monkeypatch):
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", "synthetic")
    stream = Bytes(events(), httpx.ReadError("never consumed after explicit DONE"))
    result = await AgentArtsClient(configuration(mode="sse"), transport=httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream))).send("fake")
    assert result.text == "灾后🌧\n第二行" and stream.closed


@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.ConnectTimeout])
@pytest.mark.parametrize("succeed", [True, False])
async def test_only_connect_errors_get_at_most_two_retries(monkeypatch, error_type, succeed):
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", "synthetic-secret")
    count = 0
    def handle(request):
        nonlocal count
        count += 1
        if count < 3 or not succeed:
            raise error_type("synthetic-secret must not escape", request=request)
        return httpx.Response(200, json={"result": {"answer": "ok"}})
    client = AgentArtsClient(configuration(), transport=httpx.MockTransport(handle))
    if succeed:
        assert (await client.send("fake")).text == "ok"
    else:
        with pytest.raises(AgentArtsError) as error:
            await client.send("fake")
        assert error.value.attempts == 3
        assert "synthetic-secret" not in str(error.value) + repr(error.value.raw)
    assert count == 3


@pytest.mark.parametrize("error_type", [httpx.ReadTimeout, httpx.ReadError, httpx.WriteTimeout,
    httpx.WriteError, httpx.RemoteProtocolError, httpx.PoolTimeout])
async def test_all_nonconnect_transport_errors_never_retry(monkeypatch, error_type):
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", "synthetic-secret")
    count = 0
    def fail(request):
        nonlocal count
        count += 1
        raise error_type("synthetic-secret", request=request)
    with pytest.raises(AgentArtsError) as error:
        await AgentArtsClient(configuration(), transport=httpx.MockTransport(fail)).send("fake")
    assert count == error.value.attempts == 1 and "synthetic-secret" not in str(error.value)


@pytest.mark.parametrize("when", ["send", "read"])
async def test_connect_named_exception_after_send_is_not_retried(monkeypatch, when):
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", "synthetic")
    count = 0
    async def fail(request):
        nonlocal count
        count += 1
        if when == "send":
            await request.extensions["trace"]("http11.send_request_headers.started", {})
            raise httpx.ConnectError("bad transport after transmission")
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
            stream=Bytes(b'data: {"delta":{"text":"partial"}}\n\n', httpx.ConnectError("read phase")))
    with pytest.raises(AgentArtsError) as error:
        await AgentArtsClient(configuration(mode="sse"), transport=httpx.MockTransport(fail)).send("fake")
    assert count == error.value.attempts == 1 and not error.value.raw["complete"]


@pytest.mark.parametrize("mode,status,body,content_type,expected", [
    ("json", 500, b'{"error":"private"}', "application/json", "http_error"),
    ("json", 302, b"", "application/json", "http_error"),
    ("json", 200, b"invalid", "application/json", "invalid_response"),
    ("json", 200, b'{"result":{}}', "application/json", "missing_or_invalid_text"),
    ("json", 200, b'{"result":{"answer":123}}', "application/json", "missing_or_invalid_text"),
    ("sse", 200, b'data: [DONE]\n\n', "text/event-stream", "missing_or_invalid_text"),
    ("sse", 200, b'data: {"delta":{"text":1}}\n\n', "text/event-stream", "invalid_sse_text"),
    ("sse", 200, b'data: malformed\n\n', "text/event-stream", "invalid_response"),
    ("sse", 200, b'data: [DONE]\n\n', "application/json", "invalid_response"),
    ("sse", 200, b'data: {"delta":{"text":"x"}}\n', "text/event-stream", "incomplete_sse"),
])
async def test_invalid_responses_never_become_success_or_retry(monkeypatch, mode, status, body, content_type, expected):
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", "synthetic")
    count = 0
    def handle(request):
        nonlocal count
        count += 1
        return httpx.Response(status, content=body, headers={"content-type": content_type})
    with pytest.raises(AgentArtsError) as error:
        await AgentArtsClient(configuration(mode=mode), transport=httpx.MockTransport(handle)).send("fake")
    assert error.value.code == expected and count == error.value.attempts == 1
    assert not error.value.raw["complete"]


async def test_template_and_endpoint_failures_are_safe_and_do_not_send(monkeypatch):
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", "synthetic-secret")
    def forbidden(request):
        pytest.fail("invalid template/endpoint must not make a request")
    for template in ('{"x": {{ missing | tojson }}}', '{{ "".__class__.__mro__ }}', "not JSON"):
        with pytest.raises(ConfigError):
            await AgentArtsClient(configuration(body_template=template), transport=httpx.MockTransport(forbidden)).send("fake")
    with pytest.raises(ConfigError) as error:
        await AgentArtsClient(configuration(endpoint="http://127.0.0.1/?token=${DDA_TEST_AA_TOKEN}"),
            transport=httpx.MockTransport(forbidden)).send("fake")
    assert "synthetic-secret" not in str(error.value)


async def test_loaded_custom_env_header_redaction_and_no_second_expansion(tmp_path, monkeypatch):
    value = 'opaque-${DO_NOT_RESOLVE}-7291'
    monkeypatch.setenv("OPAQUE_VALUE", value)
    cfg = configuration(headers={"X-Custom-Cred": "${OPAQUE_VALUE}"})
    file = tmp_path / "config.yaml"
    file.write_text(yaml.safe_dump(cfg.model_dump()), encoding="utf-8")
    loaded = load_agentarts(file)
    def handle(request):
        assert request.headers["X-Custom-Cred"] == value
        return httpx.Response(200, json={"result": {"answer": "ok"}, "echo": value, "X-Custom-Cred": value},
                              headers={"X-Custom-Cred": value})
    result = await AgentArtsClient(loaded, transport=httpx.MockTransport(handle)).send("fake")
    assert result.text == "ok" and value not in json.dumps(asdict(result))
    assert "X-Custom-Cred" not in result.raw["body"] and "x-custom-cred" not in result.raw["headers"]
    assert file.read_text(encoding="utf-8").find(value) == -1


@pytest.mark.parametrize("error", [httpx.ReadTimeout("after partial event"), httpx.ReadError("disconnect")])
async def test_partial_sse_preserved_as_incomplete_and_not_reissued(monkeypatch, error):
    monkeypatch.setenv("DDA_TEST_AA_TOKEN", "synthetic")
    count = 0
    stream = Bytes(b'data: {"delta":{"text":"partial"}}\n\n', error)
    def handle(request):
        nonlocal count
        count += 1
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)
    with pytest.raises(AgentArtsError) as caught:
        await AgentArtsClient(configuration(mode="sse"), transport=httpx.MockTransport(handle)).send("fake")
    assert count == caught.value.attempts == 1 and not caught.value.raw["complete"] and stream.closed
    assert caught.value.raw["events"] == [{"delta": {"text": "partial"}}]
