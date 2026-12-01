"""MCP presentation schemas; strict execution contracts remain authoritative."""

import copy
import json

from ddagent.config import GatewayConfig
from ddagent.contracts.loader import Contracts
from ddagent.guards.pre import schema_for

HANDLE_DESCRIPTION = ("File parameters take handles (e.g. @in.pre_image.image_path, "
                      "@s0.mask_path); returned files are handles too.")
JSON_TEXT = "传 JSON 文本 (JSON text); the server attempts JSON decoding before strict validation."
WORKFLOW_TOOLS = {"task_open", "seg_building_damage", "ras_vectorize", "ras_area", "task_submit_answer"}


def strict_schemas(contracts: Contracts, demo_enabled: bool) -> tuple[dict, dict]:
    dora = {tool.alias: schema_for(tool) for tool in contracts.tools.values()}
    gateway = {
        "meta_inspect_scene": {"type": "object", "properties": {}, "required": []},
        "ledger_list_artifacts": {"type": "object", "properties": {}, "required": []},
        "task_submit_answer": {"type": "object", "properties": {"answer": {"type": "object"},
                               "evidence": {"type": "object"}}, "required": ["answer", "evidence"]}}
    if demo_enabled:
        gateway["task_open"] = {"type": "object", "properties": {"task_id": {"type": "string"}},
                                "required": ["task_id"]}
    return dora, gateway


def exposed_names(config: GatewayConfig, contracts: Contracts) -> list[str]:
    dora, gateway = strict_schemas(contracts, config.demo.enabled)
    names = [*dora, *gateway]
    selected = config.mcp.expose_tools
    if selected is None:
        return names
    if set(selected) - set(names):
        raise ValueError("expose_tools contains an unknown or disabled MCP alias")
    return [name for name in names if name in selected]


def _description(schema: dict, text: str) -> None:
    schema["description"] = (schema.get("description", "") + " " + text).strip()


def nonnull_schema(schema: dict) -> dict:
    """Remove a nullable wrapper without mutating the strict schema."""
    node = copy.deepcopy(schema)
    for keyword in ("anyOf", "oneOf"):
        if keyword in node:
            options = [option for option in node[keyword] if option.get("type") != "null"]
            if len(options) == 1:
                outer = {key: value for key, value in node.items() if key != keyword}
                node = {**options[0], **outer}
    if isinstance(node.get("type"), list):
        types = [kind for kind in node["type"] if kind != "null"]
        node["type"] = types[0] if len(types) == 1 else types
    if node.get("default", False) is None:
        node.pop("default")
    return node


def json_text_parameter(schema: dict) -> bool:
    node = nonnull_schema(schema)
    return "type" not in node or isinstance(node.get("type"), list) or "anyOf" in node or "oneOf" in node


def compat_schema(schema: dict) -> dict:
    node = nonnull_schema(schema)
    if json_text_parameter(node):
        # Includes Any and heterogeneous array/object unions. Decoding these
        # leaves restores the original value before the unchanged P1 pipeline.
        description = node.get("description", "")
        return {"type": "string", "description": (description + " " + JSON_TEXT).strip()}
    if "pattern" in node:
        _description(node, "Format (validated by server): " + node.pop("pattern"))
    if node.get("type") == "object":
        node["properties"] = {name: compat_schema(value) for name, value in node.get("properties", {}).items()}
        node.setdefault("additionalProperties", True)
        if isinstance(node["additionalProperties"], dict):
            node["additionalProperties"] = compat_schema(node["additionalProperties"])
    if isinstance(node.get("items"), dict):
        node["items"] = compat_schema(node["items"])
    return node


def decode_compat(value, schema: dict):
    """Decode only the parameters advertised as JSON text, never session/handles."""
    if json_text_parameter(schema):
        if isinstance(value, str):
            def invalid_constant(_):
                raise ValueError("nonfinite JSON token")
            try:
                return json.loads(value, parse_constant=invalid_constant)
            except (ValueError, RecursionError):
                return value
        return value
    node = nonnull_schema(schema)
    if isinstance(value, dict) and node.get("type") == "object":
        properties = node.get("properties", {})
        return {key: decode_compat(item, properties[key]) if key in properties else item
                for key, item in value.items()}
    if isinstance(value, list) and node.get("type") == "array":
        return [decode_compat(item, node.get("items", {})) for item in value]
    return value


def _workflow_optional_types(schema: dict) -> None:
    """N14 discovery uses the concrete branch of optional nullable parameters."""
    for name, field in schema["properties"].items():
        options = field.get("anyOf", [])
        if name in schema["required"] or len(options) != 2 or {"type": "null"} not in options:
            continue
        concrete = nonnull_schema(field)
        if isinstance(concrete.get("type"), str):
            schema["properties"][name] = concrete


def public_tools(config: GatewayConfig, contracts: Contracts, *, workflow_view: bool = False):
    from mcp import types

    dora, gateway = strict_schemas(contracts, config.demo.enabled)
    descriptions = {tool.alias: tool.description + "\n" + HANDLE_DESCRIPTION for tool in contracts.tools.values()}
    descriptions.update(meta_inspect_scene="Inspect this session's public scene receipts.",
                        ledger_list_artifacts="List committed artifacts in this session.",
                        task_submit_answer="Submit the final answer with a value_ref or reason for each numeric field.",
                        task_open="Open a whitelisted development demo task and return its session and public context.")
    if config.product:
        descriptions["task_open"] = "Open a registered damage assessment case by its case ID in task_id."
        descriptions["task_submit_answer"] = "Submit the fixed case report fields and their ledger references."
    tools = []
    for alias in exposed_names(config, contracts):
        schema = copy.deepcopy((dora | gateway)[alias])
        if alias != "task_open":
            schema["properties"]["session"] = {"type": "string", "description": "Session token from admin or task_open"}
            schema["required"] = ["session", *schema.get("required", [])]
        schema["additionalProperties"] = False
        if config.mcp.schema_profile == "compat":
            schema = compat_schema(schema)
        if workflow_view and config.product is not None and alias in WORKFLOW_TOOLS:
            _workflow_optional_types(schema)
        tools.append(types.Tool(name=alias, description=descriptions[alias], inputSchema=schema))
    return tools
