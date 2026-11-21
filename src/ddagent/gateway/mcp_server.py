"""SDK 1.27.0 low-level registration with the same transport used by FastMCP."""

import copy

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from ddagent.gateway.executor import Executor
from ddagent.hashing import canonical_json

HANDLE_DESCRIPTION = ("File parameters take handles (e.g. @in.pre_image.image_path, "
                      "@s0.mask_path); returned files are handles too.")


def build_server(executor: Executor) -> tuple[Server, StreamableHTTPSessionManager]:
    server = Server("ddagent")
    descriptions = {tool.alias: tool.description + "\n" + HANDLE_DESCRIPTION
                    for tool in executor.contracts.tools.values()}
    descriptions.update(meta_inspect_scene="Inspect this session's public scene receipts.",
                        ledger_list_artifacts="List committed artifacts in this session.",
                        task_submit_answer="Not implemented until T10.",
                        task_open="Demo only; not implemented until T10.")
    tools = []
    for alias, schema in (executor.schemas | executor.gateway_schemas).items():
        schema = copy.deepcopy(schema)
        schema["properties"]["session"] = {"type": "string", "description": "Session token from admin"}
        schema["required"] = ["session", *schema.get("required", [])]
        schema["additionalProperties"] = False
        tools.append(types.Tool(name=alias, description=descriptions[alias], inputSchema=schema))

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return tools

    # P1 must return an Observation, not an SDK isError/protocol error.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
        result = await executor.handle_call(name, arguments)
        return [types.TextContent(type="text", text=canonical_json(result))]

    return server, StreamableHTTPSessionManager(server, json_response=True, stateless=False)
