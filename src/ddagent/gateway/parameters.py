"""Static-signature JSON Schema and strict P1 validation for the T07 surface."""

import math
import re
from typing import Any

from ddagent.guards.fields import FIELD
from ddagent.schemas.tool_contracts import ContractParam


def parameter_schema(param: ContractParam) -> dict:
    annotation = param.annotation
    if annotation in {"Optional[str]", "Optional[int]"}:
        annotation = annotation[len("Optional["):-1]
    schemas = {"str": {"type": "string"}, "float": {"type": "number"}, "int": {"type": "integer"},
               "bool": {"type": "boolean"}, "ListInt": {"type": "array", "items": {"type": "integer"}},
               "OptListInt": {"type": "array", "items": {"type": "integer"}},
               "dict": {"type": "object"}, "Any": {},
               "ListOrDictStrAny": {"anyOf": [{"type": "array", "items": {"type": "object"}}, {"type": "object"}]}}
    if annotation not in schemas:
        raise ValueError("unsupported static annotation in gateway whitelist")
    schema = dict(schemas[annotation])
    if param.kind == "field_path":
        schema.update(pattern="^(?:" + FIELD + ("|" if not param.required else "") + ")$", maxLength=256,
                      description="Dictionary field segments separated by dots; never a file path")
    elif param.kind == "label_template":
        schema.update(maxLength=2048, description="Literal label with dictionary tokens such as r{item.row}; no executable expressions")
    if not param.required:
        schema["default"] = param.default
        if param.default is None:
            schema = {"anyOf": [schema, {"type": "null"}], "default": None}
    if param.kind in {"image_in", "raster_in", "vector_in"}:
        schema["description"] = "handle such as @in.pre_image.image_path or @s0.mask_path"
    return schema


def valid_type(value: Any, schema: dict) -> bool:
    if "anyOf" in schema:
        return any(valid_type(value, option) for option in schema["anyOf"])
    kind = schema.get("type")
    if kind == "number":
        return type(value) is int or (type(value) is float and math.isfinite(value))
    if kind == "integer":
        return type(value) is int
    if kind == "boolean":
        return type(value) is bool
    if kind == "string":
        return isinstance(value, str) and ("pattern" not in schema or re.fullmatch(schema["pattern"], value) is not None)
    if kind == "null":
        return value is None
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list) and all(valid_type(v, schema.get("items", {})) for v in value)
    return True


def validate_args(args: dict, schema: dict) -> bool:
    properties = schema["properties"]
    return (not (set(args) - set(properties)) and set(schema.get("required", [])) <= set(args)
            and all(valid_type(value, properties[name]) for name, value in args.items()))
