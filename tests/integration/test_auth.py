"""Auth checks do not need an application lifespan or any runtime data."""

import secrets
from pathlib import Path

import httpx
import pytest
from starlette.responses import JSONResponse

from ddagent.config import load_gateway
from ddagent.gateway.auth import AuthMiddleware, tokens


@pytest.fixture
def auth_app(monkeypatch):
    config = load_gateway(Path(__file__).resolve().parents[2] / "configs/gateway.example.yaml").auth
    agent, admin = secrets.token_urlsafe(48), secrets.token_urlsafe(48)
    monkeypatch.setenv(config.agent_token_env, agent)
    monkeypatch.setenv(config.admin_token_env, admin)

    async def endpoint(scope, receive, send):
        await JSONResponse({"ok": True})(scope, receive, send)
    return AuthMiddleware(endpoint, config), config, agent, admin


@pytest.mark.anyio
@pytest.mark.parametrize("method", ["GET", "POST", "DELETE", "PUT", "HEAD", "OPTIONS"])
@pytest.mark.parametrize("path", ["/mcp", "/admin/sessions"])
async def test_missing_wrong_and_separate_tokens(auth_app, method, path):
    app, config, agent, admin = auth_app
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for header in ("", "Bearer wrong", "Basic " + agent,
                       "Bearer " + (admin if path == "/mcp" else agent)):
            response = await client.request(method, path, headers={"Authorization": header})
            assert response.status_code == 401
        good = agent if path == "/mcp" else admin
        response = await client.request(method, path, headers={"Authorization": "Bearer " + good})
        assert response.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize("peer,expected", [("203.0.113.2", 403), ("127.0.0.1", 200), ("::1", 200)])
async def test_admin_uses_asgi_peer_not_forwarded_headers(auth_app, peer, expected):
    app, config, agent, admin = auth_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(peer, 1234)),
                                base_url="http://test") as client:
        response = await client.post("/admin/sessions", headers={
            "Authorization": "Bearer " + admin, "X-Forwarded-For": "127.0.0.1", "Forwarded": "for=127.0.0.1"})
        assert response.status_code == expected
        config.admin_allow_remote = True
        assert (await client.post("/admin/sessions", headers={"Authorization": "Bearer " + admin})).status_code == 200


@pytest.mark.parametrize("value", ["", "short"])
def test_missing_token_is_not_open(auth_app, monkeypatch, value):
    app, config, agent, admin = auth_app
    monkeypatch.setenv(config.agent_token_env, value)
    with pytest.raises(ValueError, match="32 bytes"):
        tokens(config)
