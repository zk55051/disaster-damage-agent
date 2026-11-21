"""Bearer authentication using only the trusted ASGI peer address."""

import hmac
import os

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ddagent.config import AuthConfig


def tokens(config: AuthConfig) -> tuple[bytes, bytes]:
    values = tuple(os.environ.get(name, "").encode("utf-8") for name in
                   (config.agent_token_env, config.admin_token_env))
    if any(len(value) < 32 for value in values):
        raise ValueError("agent and admin tokens must each contain at least 32 bytes")
    if hmac.compare_digest(*values):
        raise ValueError("agent and admin tokens must be different")
    return values


class AuthMiddleware:
    def __init__(self, app: ASGIApp, config: AuthConfig) -> None:
        self.app, self.config = app, config
        self.agent, self.admin = tokens(config)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        admin = path == "/admin" or path.startswith("/admin/")
        mcp = path == "/mcp" or path.startswith("/mcp/")
        if scope["type"] == "http" and (admin or mcp):
            supplied = Headers(scope=scope).get("authorization", "").split(" ", 1)
            valid = (len(supplied) == 2 and supplied[0].lower() == "bearer"
                     and hmac.compare_digest(supplied[1].encode("utf-8"),
                                             self.admin if admin else self.agent))
            if not valid:
                await JSONResponse({"error": "unauthorized"}, status_code=401,
                                   headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
                return
            peer = scope.get("client")
            if admin and not self.config.admin_allow_remote and (not peer or peer[0] not in {"127.0.0.1", "::1"}):
                await JSONResponse({"error": "admin requires loopback peer"}, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
