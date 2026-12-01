"""SDK 1.27.0 low-level registration with the same transport used by FastMCP."""

import logging

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.requests import Request

from ddagent.gateway.executor import Executor
from ddagent.gateway.schema_profiles import decode_compat, public_tools
from ddagent.hashing import canonical_json

logger = logging.getLogger(__name__)


def build_listing_server(config, contracts) -> Server:
    server = Server("ddagent")
    tools = public_tools(config, contracts)
    workflow_tools = (public_tools(config, contracts, workflow_vector_number=True)
                      if config.product is not None else None)

    @server.list_tools()
    async def list_tools(request: types.ListToolsRequest) -> types.ListToolsResult:
        # SDK also invokes this handler with None to refresh a missing cache
        # entry. Count only incoming tools/list requests in the audit summary.
        if request is not None:
            logger.info("mcp_request method=tools/list tool_count=%d", len(tools))
            if workflow_tools is not None:
                http = server.request_context.request
                if isinstance(http, Request) and http.headers.get("x-dda-tool-view") == "workflow-vector-number":
                    return types.ListToolsResult(tools=workflow_tools)
        return types.ListToolsResult(tools=tools)

    return server


def build_server(executor: Executor) -> tuple[Server, StreamableHTTPSessionManager]:
    server = build_listing_server(executor.config, executor.contracts)
    compat = executor.config.mcp.schema_profile == "compat"
    schemas = executor.schemas | executor.gateway_schemas

    # P1 must return an Observation, not an SDK isError/protocol error.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
        logger.info("mcp_request method=tools/call")
        if (compat and name in schemas and
                len(canonical_json(arguments).encode("utf-8")) <= executor.config.budgets.max_args_bytes):
            arguments = decode_compat(arguments, schemas[name])
        result = await executor.handle_call(name, arguments)
        return [types.TextContent(type="text", text=canonical_json(result))]

    transport = executor.config.mcp.transport
    # json_response=True: every POST is answered with one JSON body, never a
    # held-open SSE stream. GET /mcp is gated in app.MCPTransport (N04).
    return server, StreamableHTTPSessionManager(
        server, json_response=True, stateless=transport.stateless,
        session_idle_timeout=None if transport.stateless else transport.session_idle_timeout_s)
