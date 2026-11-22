"""Single-process Starlette application with an owned MCP/Bridge lifespan."""

import subprocess
import time
from contextlib import asynccontextmanager

import anyio
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route

from ddagent import __version__
from ddagent.config import GatewayConfig, PathsConfig
from ddagent.contracts.loader import Contracts
from ddagent.dora_bridge.base import Bridge
from ddagent.gateway.admin import routes
from ddagent.gateway.auth import AuthMiddleware, tokens
from ddagent.gateway.evidence import routes as evidence_routes
from ddagent.gateway.evidence import signing_secret
from ddagent.gateway.executor import Executor
from ddagent.gateway.mcp_server import build_server
from ddagent.gateway.selfcheck import selfcheck
from ddagent.gateway.sessions import SessionStore


class MCPTransport:
    def __init__(self, manager):
        self.manager = manager

    async def __call__(self, scope, receive, send):
        await self.manager.handle_request(scope, receive, send)


async def load_cache_index(cache) -> dict:
    return await anyio.to_thread.run_sync(cache.load_index)


def create_app(gateway_cfg: GatewayConfig, paths_cfg: PathsConfig, contracts: Contracts, bridge: Bridge) -> Starlette:
    tokens(gateway_cfg.auth)
    signing_secret(gateway_cfg)
    store = SessionStore(gateway_cfg, paths_cfg)
    executor = Executor(gateway_cfg, contracts, store, bridge)
    server, manager = build_server(executor)
    started = time.monotonic()
    commit = "unknown"

    @asynccontextmanager
    async def lifespan(app: Starlette):
        nonlocal commit, started
        await anyio.to_thread.run_sync(selfcheck, gateway_cfg, paths_cfg)
        if bridge.temp_root.resolve() != paths_cfg.bridge_tmp.resolve():
            raise RuntimeError("Bridge temp root differs from gateway paths")
        try:
            await bridge.start()
            app.state.cache_index = await load_cache_index(executor.cache)
            await anyio.to_thread.run_sync(store.load)
            result = await anyio.to_thread.run_sync(lambda: subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=False))
            commit = result.stdout.strip() if result.returncode == 0 else "unknown"
            started = time.monotonic()
            async with manager.run():
                yield
        finally:
            with anyio.CancelScope(shield=True):
                await bridge.stop()

    async def health(request):
        return JSONResponse({"ok": True, "version": __version__, "ddagent_commit": commit,
                             "dora_commit": contracts.dora_commit,
                             "bridge": {"mode": gateway_cfg.bridge.mode, "servers_alive": bridge.alive()},
                             "cuda": bool(getattr(bridge, "cuda_available", False)),
                             "uptime_s": time.monotonic() - started})

    app = Starlette(routes=[Route("/healthz", health),
                            Route("/mcp", MCPTransport(manager), methods=["GET", "POST", "DELETE"]),
                            *routes(store), *evidence_routes(store)], middleware=[Middleware(AuthMiddleware, config=gateway_cfg.auth)],
                    lifespan=lifespan)
    app.router.redirect_slashes = False
    app.state.sessions, app.state.executor = store, executor
    app.state.bridge, app.state.mcp_server, app.state.mcp_manager = bridge, server, manager
    return app
