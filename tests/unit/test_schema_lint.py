"""Platform schema diagnostics use actual SDK listing, without model startup."""

import copy
from pathlib import Path

import pytest
from mcp import types

from ddagent.config import MCPConfig, load_gateway
from ddagent.contracts.loader import load_contracts
from ddagent.gateway.schema_profiles import compat_schema, decode_compat, public_tools
from ddagent.ops.schema_lint import FINDINGS, lint_schemas, lint_tool, remote_tools

ROOT = Path(__file__).resolve().parents[2]


def test_all_diagnostics_and_empty_properties_is_not_an_empty_schema():
    tool = types.Tool(name="synthetic", description="x" * 1025, inputSchema={
        "type": "object", "additionalProperties": False, "properties": {
            "nullable": {"anyOf": [{"type": "string", "pattern": "x", "format": "date"}, {"type": "null"}],
                         "default": None}, "union": {"oneOf": [{"type": "integer"}, {"type": "string"}]},
            "any": {}, "object": {"type": "object"}, "okay": {"type": "object", "properties": {}}}})
    row = lint_tool(tool)
    assert all(row["flags"][name] for name in FINDINGS)
    assert row["findings"]["empty_schema"] == ["/inputSchema/properties/any"]
    assert row["findings"]["object_without_properties"] == ["/inputSchema/properties/object"]


def test_compat_changes_only_presentation_and_preserves_required_constraints():
    strict = {"type": "object", "required": ["count", "payload"], "additionalProperties": False,
        "properties": {"count": {"type": "integer"}, "payload": {},
            "optional": {"anyOf": [{"type": "array", "items": {"type": "integer"}}, {"type": "null"}], "default": None},
            "answer": {"type": "object"}, "field": {"type": "string", "pattern": "^[a-z]+$"}}}
    original = copy.deepcopy(strict)
    converted = compat_schema(strict)
    assert strict == original and converted["required"] == ["count", "payload"]
    assert converted["additionalProperties"] is False
    assert converted["properties"]["optional"] == {"type": "array", "items": {"type": "integer"}}
    assert converted["properties"]["answer"] == {"type": "object", "properties": {}, "additionalProperties": True}
    assert "^[a-z]+$" in converted["properties"]["field"]["description"]
    flags = lint_tool(types.Tool(name="synthetic", inputSchema=converted))["flags"]
    assert not any(flags[key] for key in ("anyOf", "oneOf", "type_null", "empty_schema", "pattern", "default_null"))
    assert "传 JSON 文本" in converted["properties"]["payload"]["description"]
    assert decode_compat({"count": "3", "payload": "3", "field": "x"}, strict) == {
        "count": "3", "payload": 3, "field": "x"}
    assert decode_compat("not json", {}) == "not json"
    assert decode_compat("NaN", {}) == "NaN"


@pytest.mark.anyio
@pytest.mark.parametrize("profile", ["strict", "compat"])
async def test_lint_reads_actual_local_tools_list_and_detects_profile(tmp_path, profile):
    config = load_gateway(ROOT / "configs/gateway.example.yaml")
    config.demo.enabled = True
    config.mcp = MCPConfig(schema_profile=profile)
    contracts = load_contracts(ROOT / "configs/tool_contracts.json")
    report = await lint_schemas(config=config, contracts=contracts, output=tmp_path / "lint.json")
    assert report["source"] == "local_tools/list" and report["tool_count"] == 12
    assert {row["name"] for row in report["tools"]} == {tool.name for tool in public_tools(config, contracts)}
    assert (report["summary"]["anyOf"] > 0) is (profile == "strict")
    if profile == "compat":
        assert all(report["summary"][key] == 0 for key in
                   ("anyOf", "oneOf", "type_null", "empty_schema", "object_without_properties", "pattern", "default_null"))


@pytest.mark.anyio
@pytest.mark.parametrize("url", ["http://gateway.invalid/mcp", "https://user:pass@gateway.invalid/mcp",
    "https://gateway.invalid/mcp?token=secret", "https://gateway.invalid/admin", "https://gateway.invalid/#secret"])
async def test_remote_lint_rejects_unsafe_endpoint_before_network(url):
    with pytest.raises(ValueError):
        await remote_tools(url, "synthetic" * 8, 10)


def test_bad_exposure_list_fails_before_runtime():
    config = load_gateway(ROOT / "configs/gateway.example.yaml")
    contracts = load_contracts(ROOT / "configs/tool_contracts.json")
    config.mcp = MCPConfig(expose_tools=["task_open"])
    with pytest.raises(ValueError, match="disabled"):
        public_tools(config, contracts)
    config.mcp = MCPConfig(expose_tools=[])
    assert public_tools(config, contracts) == []
    with pytest.raises(ValueError):
        MCPConfig(expose_tools=["ras_area", "ras_area"])
