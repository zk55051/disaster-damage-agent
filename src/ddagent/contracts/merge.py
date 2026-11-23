"""Merge reviewed semantic overrides with read-only AST signatures."""

from pathlib import Path
from typing import Any

import yaml

from ddagent.contracts.loader import Contracts
from ddagent.hashing import canonical_json, sha256_text
from ddagent.schemas.tool_contracts import (
    ContractsContent,
    DoraToolsSchema,
    Overrides,
    ParamSemantics,
    ToolContract,
    Whitelist,
    validate_semantics,
    validate_tool_capacity,
)


class _UniqueLoader(yaml.SafeLoader):
    pass


def _mapping(loader: _UniqueLoader, node: yaml.MappingNode) -> dict:
    result: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in result:
            raise ValueError(f"duplicate YAML key: {key}")
        result[key] = loader.construct_object(value_node, deep=True)
    return result


_UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def load_overrides(path: str | Path) -> Overrides:
    """Use safe YAML parsing; duplicate mappings must never silently overwrite."""
    try:
        raw = yaml.load(Path(path).read_text(encoding="utf-8"), Loader=_UniqueLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid overrides YAML: {exc}") from exc
    return Overrides.model_validate(raw)


def load_whitelist(path: str | Path) -> Whitelist:
    return Whitelist.model_validate_json(Path(path).read_text(encoding="utf-8"))


def merge_contracts(
    schema: DoraToolsSchema, overrides: Overrides, whitelist: Whitelist | None = None,
) -> Contracts:
    """Validate all overrides before selecting and hashing whitelist contracts."""
    for name, semantic in overrides.tools.items():
        if name not in schema.tools:
            raise ValueError(f"overrides: unknown tool {name}")
        validate_semantics(name, schema.tools[name], semantic)
    selected = whitelist.tools if whitelist is not None else overrides.initial_whitelist
    validate_tool_capacity(overrides.version, overrides.dora_tool_limit, len(selected))
    tools = {}
    for name in sorted(selected):
        if name not in schema.tools:
            raise ValueError(f"whitelist: unknown tool {name}")
        if name not in overrides.tools:
            raise ValueError(f"whitelist tool {name} has no overrides entry")
        static, semantic = schema.tools[name], overrides.tools[name]
        data = static.model_dump(mode="json") | semantic.model_dump(mode="json", exclude={"params"})
        data["params"] = {
            param: signature.model_dump(mode="json")
            | semantic.params.get(param, ParamSemantics()).model_dump(mode="json")
            for param, signature in static.params.items()
        }
        tools[name] = ToolContract.model_validate(data)
    warnings = []
    if whitelist is None:
        warnings.append("Formal whitelist absent; using overrides initial_whitelist (not formal approval).")
    elif whitelist.approved_by is None:
        warnings.append("Formal whitelist has approved_by=null; no human approval is recorded.")
    capacity = {"dora_tool_limit": overrides.dora_tool_limit} if overrides.version == 2 else {}
    content = ContractsContent(
        version=overrides.version, dora_commit=schema.dora_commit,
        whitelist_source="formal" if whitelist is not None else "initial", whitelist=whitelist,
        gateway_tools=overrides.gateway_tools, global_empty_notes=overrides.global_empty_notes,
        warnings=warnings, tools=tools, **capacity,
    ).model_dump(mode="json")
    return Contracts.model_validate(content | {"contracts_sha256": sha256_text(canonical_json(content))})
