"""Offline real MCP transport, synthetic TLS and credential boundaries."""

import json
import ssl
from pathlib import Path

import httpx
import pytest

from ddagent.ops.check_public import check_public, origin

pytestmark = pytest.mark.anyio
TOKEN = "synthetic-public-agent-" + "a" * 40
BASE = "https://gateway.invalid"
NAMES = ["ras_area", "task_open"]


def tls_ok(host, port, context, timeout):
    assert (host, port) == ("gateway.invalid", 443)
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert timeout > 0
    return {"ok": True, "chain": ["synthetic-certificate-fingerprint"]}


class Service:
    def __init__(self, *, admin=404, health=True, names=None, redirect=False, unauthenticated=401, get=405,
                 allow="POST, DELETE"):
        self.admin, self.health, self.names = admin, health, NAMES if names is None else names
        self.get = get
        self.allow = allow
        self.redirect = redirect
        self.requests = []
        self.unauthenticated = unauthenticated

    def __call__(self, request):
        self.requests.append(request)
        assert request.url.host == "gateway.invalid"
        if request.url.path != "/mcp":
            assert "Authorization" not in request.headers and "Cookie" not in request.headers
        elif "Authorization" in request.headers:
            assert request.headers["Authorization"] == "Bearer " + TOKEN
        else:
            return httpx.Response(self.unauthenticated)
        if self.redirect:
            return httpx.Response(307, headers={"location": "https://elsewhere.invalid/?token=" + TOKEN})
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"ok": self.health, "secret": TOKEN})
        if request.url.path == "/admin/sessions":
            return httpx.Response(self.admin, json={"secret": TOKEN})
        if request.method == "GET":
            assert request.headers["Accept"] == "text/event-stream"
            if self.get == 200:
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b": ping\n\n")
            return httpx.Response(self.get, headers={} if self.allow is None else {"allow": self.allow})
        if request.method == "DELETE":
            return httpx.Response(405)
        body = json.loads(request.content)
        if "id" not in body:
            return httpx.Response(202)
        if body["method"] == "initialize":
            result = {"protocolVersion": body["params"]["protocolVersion"],
                      "capabilities": {"tools": {}}, "serverInfo": {"name": TOKEN, "version": "synthetic"}}
        else:
            assert body["method"] == "tools/list"
            result = {"tools": [{"name": name, "inputSchema": {"type": "object"}} for name in self.names]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})


async def probe(tmp_path, service, **changes):
    kwargs = {"expected_url": BASE, "agent_token": TOKEN, "expected_tools": NAMES,
              "output": tmp_path / "result.json", "tls_checker": tls_ok,
              "transport": httpx.MockTransport(service)}
    url = changes.pop("url", BASE)
    kwargs.update(changes)
    return await check_public(url, **kwargs)


async def test_real_sdk_initialize_list_and_credentialless_admin(tmp_path):
    service = Service()
    result = await probe(tmp_path, service)
    assert result["ok"] and result["checks"]["mcp"]["initialized"]
    assert result["checks"]["admin"]["credentials_sent"] is False
    assert result["checks"]["unauthenticated_mcp"]["ok"] is True
    assert TOKEN not in (tmp_path / "result.json").read_text()
    assert {r.url.path for r in service.requests} == {"/healthz", "/mcp", "/admin/sessions"}


@pytest.mark.parametrize("kwargs,key", [({"admin": 200}, "admin"), ({"admin": 401}, "admin"),
    ({"admin": 403}, "admin"), ({"health": "yes"}, "health"), ({"health": False}, "health"),
    ({"names": [*NAMES, "unknown"]}, "mcp"), ({"names": NAMES * 2}, "mcp"),
    ({"names": []}, "mcp"), ({"redirect": True}, "admin")])
async def test_fail_closed_status_health_and_whitelist(tmp_path, kwargs, key):
    service = Service(**kwargs)
    result = await probe(tmp_path, service)
    assert result["ok"] is False and result["checks"][key]["ok"] is False
    assert all(r.url.host == "gateway.invalid" for r in service.requests)


async def test_explicit_legacy_caddy_status(tmp_path):
    result = await probe(tmp_path, Service(admin=403), admin_status=403)
    assert result["ok"] and result["checks"]["admin"]["expected_status"] == 403


@pytest.mark.parametrize("status", [200, 202, 307, 403, 404, 500])
async def test_unauthenticated_mcp_must_be_401(tmp_path, status):
    result = await probe(tmp_path, Service(unauthenticated=status))
    assert not result["ok"] and not result["checks"]["unauthenticated_mcp"]["ok"]


@pytest.mark.parametrize("url", ["http://gateway.invalid", "https://other.invalid", "https://gateway.invalid:0",
    "https://gateway.invalid:", "https://gateway.invalid:8443", "https://user:pass@gateway.invalid",
    BASE + "/mcp", BASE + "?token=secret", BASE + "#fragment", BASE + "\\evil", BASE + "\n"])
async def test_invalid_origin_never_sends_credentials(tmp_path, url):
    service = Service()
    result = await check_public(url, expected_url=BASE, agent_token=TOKEN, expected_tools=NAMES,
        output=tmp_path / "result.json", tls_checker=tls_ok, transport=httpx.MockTransport(service))
    assert result["ok"] is False and service.requests == []


async def test_failed_tls_no_http_or_unverified_retry(tmp_path):
    service = Service()
    calls = []
    def failed(*args):
        calls.append(args)
        assert args[2].verify_mode == ssl.CERT_REQUIRED
        return {"ok": False, "verify_code": 20, "verify_message": "unable to build chain " + TOKEN,
                "chain": [], "chain_available": False, "chain_note": "unavailable on failed handshake"}
    result = await probe(tmp_path, service, tls_checker=failed)
    assert not result["ok"] and len(calls) == 1 and service.requests == []
    assert result["checks"]["tls"]["verify_code"] == 20
    assert TOKEN not in (tmp_path / "result.json").read_text()


async def test_transport_exception_not_written(tmp_path):
    def bad(request):
        raise httpx.ConnectError("Bearer " + TOKEN + " https://invalid/?sig=synthetic-signature")
    result = await probe(tmp_path, bad)
    text = (tmp_path / "result.json").read_text()
    assert not result["ok"] and TOKEN not in text and "synthetic-signature" not in text


def test_explicit_origin_port_is_not_defaulted():
    assert origin(BASE + ":443") == origin(BASE)
    with pytest.raises(ValueError):
        origin(BASE + ":0")


async def test_local_http_service_via_injected_test_transport(tmp_path):
    """Real loopback I/O with TLS injected; there is no CLI HTTP bypass."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    service = Service()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def process(self):
            data = self.rfile.read(int(self.headers.get("content-length", "0")))
            response = service(httpx.Request(self.command, BASE + self.path, headers=dict(self.headers), content=data))
            self.send_response(response.status_code)
            for name, value in response.headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(response.content)
        do_GET = do_POST = do_DELETE = process

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    class Loopback(httpx.AsyncBaseTransport):
        def __init__(self):
            self.real = httpx.AsyncHTTPTransport()

        async def handle_async_request(self, request):
            url = request.url.copy_with(scheme="http", host="127.0.0.1", port=server.server_port)
            return await self.real.handle_async_request(httpx.Request(request.method, url,
                headers=request.headers, content=request.content))

        async def aclose(self):
            await self.real.aclose()
    try:
        result = await check_public(BASE, expected_url=BASE, agent_token=TOKEN, expected_tools=NAMES,
            output=Path(tmp_path / "result.json"), tls_checker=tls_ok, transport=Loopback())
        assert result["ok"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def test_get_stream_must_be_refused_by_default(tmp_path):
    result = await probe(tmp_path, Service())
    assert result["ok"] and result["checks"]["mcp_get_stream"] == {
        "ok": True, "http_status": 405, "expected_status": 405, "allow": "POST, DELETE"}


@pytest.mark.parametrize("status", [200, 400, 404])
async def test_offered_or_broken_get_stream_fails(tmp_path, status):
    result = await probe(tmp_path, Service(get=status))
    assert result["ok"] is False and result["checks"]["mcp_get_stream"]["http_status"] == status


@pytest.mark.parametrize("allow", [None, "", "   "])
async def test_get_405_requires_allow_header(tmp_path, allow):
    result = await probe(tmp_path, Service(allow=allow))
    assert result["ok"] is False and result["checks"]["mcp_get_stream"]["ok"] is False


async def test_get_stream_check_skipped_when_configured(tmp_path):
    service = Service(get=200)
    result = await probe(tmp_path, service, get_stream=True)
    assert result["ok"] and result["checks"]["mcp_get_stream"]["skipped"] == "get_stream_enabled"
    assert not any(r.method == "GET" and r.url.path == "/mcp" for r in service.requests)
