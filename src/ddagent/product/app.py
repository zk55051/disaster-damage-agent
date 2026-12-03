"""Loopback case registration, independent MCP sessions and signed reports."""

import json
from contextlib import asynccontextmanager

import anyio
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route

from ddagent.data.io import read_json
from ddagent.gateway.admin import routes as admin_routes
from ddagent.gateway.app import MCPTransport
from ddagent.gateway.auth import AuthMiddleware, tokens
from ddagent.gateway.evidence import signing_secret
from ddagent.gateway.mcp_server import build_server
from ddagent.gateway.mcp_trace import MCPTrace
from ddagent.gateway.selfcheck import selfcheck
from ddagent.ledger import store as disk
from ddagent.ops.redact import redact
from ddagent.product.report import routes as report_routes
from ddagent.product.runtime import CaseRuntime
from ddagent.product.upload import loopback_origin, upload_routes
from ddagent.product.workbench import Workbench


def create_product_app(config, paths, contracts, bridge) -> Starlette:
    _, admin = tokens(config.auth)
    signing_secret(config)
    runtime = CaseRuntime(config, paths, contracts, bridge)
    workbench = Workbench(runtime, config, admin)
    server, manager = build_server(runtime)

    @asynccontextmanager
    async def lifespan(app):
        await anyio.to_thread.run_sync(selfcheck, config, paths)
        try:
            await anyio.to_thread.run_sync(runtime.load)
            async with manager.run():
                yield
        finally:
            with anyio.CancelScope(shield=True):
                await runtime.stop()

    async def health(request):
        bridge_health = runtime.bridge_health()
        return JSONResponse({"ok": runtime.ready and all(bridge_health["servers_alive"].values()), "mode": "product",
                             "bridge": bridge_health,
                             "dora_commit": contracts.dora_commit})

    async def question(request):
        if not loopback_origin(request):
            return JSONResponse({"error": "仅限本机"}, status_code=403)
        token = request.path_params["session"]
        store = runtime.find_store(token)
        if store is None:
            return JSONResponse({"error": "案例会话不存在"}, status_code=404)
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 32768:
                    return JSONResponse({"error": "提问过长"}, status_code=413)
                body.extend(chunk)
            payload = json.loads(body)
            value = payload["question"]
            if (set(payload) != {"question"} or not isinstance(value, str) or not value.strip()
                    or len(value) > 4000 or redact(value, secrets=(token,)) != value or store.redact(value) != value):
                raise ValueError
            session = store.get(token)
            async with store.locks[token]:
                path = disk.child(store.directory(session), "case_question.json")
                if path.exists():
                    if await anyio.to_thread.run_sync(read_json, path) == payload:
                        return JSONResponse({"recorded": True})
                    return JSONResponse({"error": "已登记其他提问"}, status_code=409)
                calls = store.calls[token]
                if (await anyio.to_thread.run_sync(store.expire, session) or len(calls) != 1
                        or calls[0].tool_alias != "task_open" or calls[0].status != "SUCCEEDED"):
                    return JSONResponse({"error": "请在打开案例后、分析前登记提问"}, status_code=409)
                await anyio.to_thread.run_sync(disk.write_json, path, payload)
                return JSONResponse({"recorded": True}, status_code=201)
        except (TypeError, KeyError, ValueError, RecursionError):
            return JSONResponse({"error": "无效提问"}, status_code=400)
        except OSError:
            return JSONResponse({"error": "提问写入失败，未完成"}, status_code=503)

    routes = [Route("/healthz", health), Route("/mcp", MCPTransport(manager, config.mcp.transport),
              methods=["GET", "POST", "DELETE"]), *admin_routes(None, find_case_store=runtime.find_store),
              Route("/admin/sessions/{session}/case-question", question, methods=["POST"]),
              *workbench.routes(), *upload_routes(runtime.registry, admin), *report_routes(config, runtime.find_store)]
    app = Starlette(routes=routes, middleware=[Middleware(MCPTrace), Middleware(AuthMiddleware, config=config.auth)],
                    lifespan=lifespan)
    app.router.redirect_slashes = False
    app.state.executor, app.state.mcp_server, app.state.mcp_manager = runtime, server, manager
    app.state.workbench = workbench
    return app
