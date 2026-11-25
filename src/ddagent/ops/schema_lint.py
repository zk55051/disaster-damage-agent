"""Read actual MCP tools/list responses and report platform-sensitive constructs."""

import math
import os
import ssl
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.memory import create_connected_server_and_client_session

from ddagent.ledger import store as disk
from ddagent.timeutil import utc_now_iso

FINDINGS = ("anyOf", "oneOf", "type_null", "empty_schema", "object_without_properties", "pattern",
            "additionalProperties_false", "default_null", "format", "long_description")


def lint_tool(tool) -> dict:
    findings = {name: [] for name in FINDINGS}

    def walk(node, path):
        if not isinstance(node, dict):
            return
        if not node:
            findings["empty_schema"].append(path)
        for keyword in ("anyOf", "oneOf", "pattern", "format"):
            if keyword in node:
                findings[keyword].append(path + "/" + keyword)
        kind = node.get("type")
        if kind == "null" or isinstance(kind, list) and "null" in kind:
            findings["type_null"].append(path + "/type")
        if (kind == "object" or isinstance(kind, list) and "object" in kind) and "properties" not in node:
            findings["object_without_properties"].append(path)
        if node.get("additionalProperties") is False:
            findings["additionalProperties_false"].append(path + "/additionalProperties")
        if "default" in node and node["default"] is None:
            findings["default_null"].append(path + "/default")
        if len(node.get("description", "")) > 1024:
            findings["long_description"].append(path + "/description")
        for keyword in ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas"):
            for name, child in node.get(keyword, {}).items():
                escaped = name.replace("~", "~0").replace("/", "~1")
                walk(child, path + "/" + keyword + "/" + escaped)
        for keyword in ("allOf", "anyOf", "oneOf", "prefixItems"):
            for index, child in enumerate(node.get(keyword, [])):
                walk(child, path + "/" + keyword + "/" + str(index))
        for keyword in ("items", "additionalProperties", "contains", "not", "if", "then", "else",
                        "propertyNames", "unevaluatedProperties"):
            if keyword in node:
                walk(node[keyword], path + "/" + keyword)

    walk(tool.inputSchema, "/inputSchema")
    if len(tool.description or "") > 1024:
        findings["long_description"].append("/description")
    return {"name": tool.name, "description_chars": len(tool.description or ""),
            "flags": {name: bool(paths) for name, paths in findings.items()}, "findings": findings}


async def collect_tools(session: ClientSession) -> list:
    await session.initialize()
    tools, cursors, cursor = [], set(), None
    for _ in range(16):
        result = await session.list_tools(cursor=cursor)
        tools.extend(result.tools)
        cursor = result.nextCursor
        if not cursor:
            if len({tool.name for tool in tools}) != len(tools):
                raise ValueError("duplicate tool names")
            return tools
        if cursor in cursors:
            raise ValueError("repeated tools/list cursor")
        cursors.add(cursor)
    raise ValueError("tools/list pagination limit exceeded")


async def local_tools(config, contracts) -> list:
    from ddagent.gateway.mcp_server import build_listing_server

    # Same listing handler as the live gateway, real SDK initialize/tools/list;
    # no model, Bridge, runtime data root or authentication secret is needed.
    async with create_connected_server_and_client_session(build_listing_server(config, contracts)) as session:
        return await collect_tools(session)


async def remote_tools(url: str, token: str, timeout_s: float) -> list:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or
            parsed.password is not None or parsed.query or parsed.fragment or "\\" in url or
            any(ord(c) < 33 for c in url) or parsed.path not in ("", "/", "/mcp")):
        raise ValueError("lint requires an HTTPS MCP endpoint without credentials or query")
    if not math.isfinite(timeout_s) or timeout_s <= 0 or len(token.encode()) < 32:
        raise ValueError("invalid timeout or missing agent token")
    endpoint = url.rstrip("/") if parsed.path == "/mcp" else url.rstrip("/") + "/mcp"
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token},
            verify=ssl.create_default_context(), trust_env=False, follow_redirects=False, timeout=timeout_s) as http:
        async with streamable_http_client(endpoint, http_client=http) as (rx, tx, _):
            async with ClientSession(rx, tx, read_timeout_seconds=timedelta(seconds=timeout_s)) as session:
                return await collect_tools(session)


async def lint_schemas(*, config, contracts, output, url: str | None = None, timeout_s: float = 30) -> dict:
    token = os.environ.get(config.auth.agent_token_env, "")
    tools = await remote_tools(url, token, timeout_s) if url else await local_tools(config, contracts)
    rows = [lint_tool(tool) for tool in tools]
    report = {"at": utc_now_iso(), "ok": True, "source": "remote_tools/list" if url else "local_tools/list",
              "schema_profile": None if url else config.mcp.schema_profile, "tool_count": len(rows),
              "summary": {name: sum(row["flags"][name] for row in rows) for name in FINDINGS}, "tools": rows}
    from ddagent.ops.redact import redact

    def clean(value):
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if isinstance(value, list):
            return [clean(item) for item in value]
        return redact(value, secrets=(token,) if token else ()) if isinstance(value, str) else value

    report = clean(report)
    output.parent.mkdir(parents=True, exist_ok=True)
    disk.write_json(output, report)
    return report
