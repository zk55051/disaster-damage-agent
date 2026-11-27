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
from ddagent.dora_bridge.paths import unaliased_child
from ddagent.gateway.admin import routes
from ddagent.gateway.auth import AuthMiddleware, tokens
from ddagent.gateway.evidence import routes as evidence_routes
from ddagent.gateway.evidence import signing_secret
from ddagent.gateway.executor import Executor
from ddagent.gateway.health import snapshot
from ddagent.gateway.mcp_server import build_server
from ddagent.gateway.mcp_trace import MCPTrace
from ddagent.gateway.selfcheck import selfcheck
from ddagent.gateway.sessions import SessionStore
from ddagent.gateway.warmup import warmup


class MCPTransport:
    """Streamable HTTP endpoint. N04: no standalone GET SSE stream by default.

    The MCP spec lets a server answer GET with 405 when it offers no
    server-initiated stream. The gateway never pushes requests/notifications,
    and a held-open GET left the AgentArts runtime unable to send tools/list.
    """

    def __init__(self, manager, transport=None):
        self.manager = manager
        self.get_stream = bool(getattr(transport, "get_stream", True))
        self.allow = "POST" if getattr(transport, "stateless", False) else "POST, DELETE"

    async def __call__(self, scope, receive, send):
        if scope["method"] == "GET" and not self.get_stream:
            await JSONResponse({"jsonrpc": "2.0", "id": None, "error": {
                "code": -32000, "message": "Method Not Allowed: standalone SSE stream not offered"}},
                status_code=405, headers={"Allow": self.allow})(scope, receive, send)
            return
        await self.manager.handle_request(scope, receive, send)


async def load_cache_index(cache) -> dict:
    return await anyio.to_thread.run_sync(cache.load_index)


def create_app(gateway_cfg: GatewayConfig, paths_cfg: PathsConfig, contracts: Contracts,
               bridge: Bridge | None) -> Starlette:
    if gateway_cfg.product is not None:
        from ddagent.product.app import create_product_app
        return create_product_app(gateway_cfg, paths_cfg, contracts, bridge)
    if bridge is None:
        raise ValueError("benchmark mode requires a bridge")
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
        cache_root = unaliased_child(paths_cfg.cache_root.parent, paths_cfg.cache_root.name)
        await anyio.to_thread.run_sync(lambda: cache_root.mkdir(parents=True, exist_ok=True))
        unaliased_child(cache_root.parent, cache_root.name)
        if bridge.temp_root.resolve() != paths_cfg.bridge_tmp.resolve():
            raise RuntimeError("Bridge temp root differs from gateway paths")
        try:
            await bridge.start()
            app.state.cache_index = await load_cache_index(executor.cache)
            await anyio.to_thread.run_sync(store.load)
            app.state.warmup = {"status": "disabled"}
            if gateway_cfg.bridge.warmup:
                from pathlib import Path
                app.state.warmup = await warmup(bridge, Path.cwd() / "tests/fixtures/rasters",
                                                gateway_cfg.bridge.step_timeout_s)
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
        status = await anyio.to_thread.run_sync(snapshot, gateway_cfg, paths_cfg, store, executor.cache, bridge)
        status["warmup"] = getattr(app.state, "warmup", {"status": "unknown"})
        status["ok"] = status["ok"] and status["warmup"]["status"] in {"disabled", "succeeded"}
        return JSONResponse({**status, "version": __version__, "ddagent_commit": commit,
                             "dora_commit": contracts.dora_commit,
                             "cuda": bool(getattr(bridge, "cuda_available", False)),
                             "uptime_s": time.monotonic() - started})

    app = Starlette(routes=[Route("/healthz", health),
                            Route("/mcp", MCPTransport(manager, gateway_cfg.mcp.transport),
                                  methods=["GET", "POST", "DELETE"]),
                            *routes(store), *evidence_routes(store)],
                    # Trace is outermost so rejected (401) exchanges are recorded too.
                    middleware=[Middleware(MCPTrace), Middleware(AuthMiddleware, config=gateway_cfg.auth)],
                    lifespan=lifespan)
    app.router.redirect_slashes = False
    app.state.sessions, app.state.executor = store, executor
    app.state.bridge, app.state.mcp_server, app.state.mcp_manager = bridge, server, manager
    return app
