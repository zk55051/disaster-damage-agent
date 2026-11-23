"""Explicit scalar sources shared by input resolution and answer provenance."""

import math
import re
from typing import Any

from ddagent.schemas.calls import Binding, ToolCallRecord
from ddagent.schemas.common import Scope
from ddagent.schemas.tool_contracts import ToolContract

VALUE_REF = re.compile(r"@s([0-9]+)\.([A-Za-z0-9_-]+)\Z")
PUBLIC_REF = re.compile(r"@public\.([A-Za-z][A-Za-z0-9_]{0,63})\Z")
SOURCE_PATTERN = r"^(?:@s[0-9]+\.[A-Za-z0-9_-]+|@public\.[A-Za-z][A-Za-z0-9_]{0,63})$"
EVIDENCE_ROLES = {"evidence", "area_m2", "volume_m3"}


def finite_number(value: Any) -> bool:
    try:
        return type(value) in {int, float} and math.isfinite(value)
    except OverflowError:
        return False


def scalar_source(expression: str, role: str, tools: dict[str, ToolContract], calls: list[ToolCallRecord],
                  scope: Scope, before: int, metadata: dict) -> tuple[int | float, ToolCallRecord | None]:
    """Resolve one exact public source; never infer provenance from equal numbers."""
    match = VALUE_REF.fullmatch(expression)
    if role in EVIDENCE_ROLES and match:
        candidates = [c for c in calls if c.scope == scope and c.status == "SUCCEEDED"
                      and c.step_idx == int(match[1]) and c.step_idx < before]
        if len(candidates) == 1:
            call = candidates[0]
            tool = tools.get(call.tool)
            fields = (tool.scalar_flow.outputs if tool and tool.scalar_flow else
                      tool.value_outputs if tool and tool.category in {"stat", "vector_op", "poi"} else [])
            value = (call.raw_output or {}).get(match[2])
            quantity_ok = role == "evidence" or (tool and tool.scalar_quantities.get(match[2]) == role)
            if match[2] in fields and finite_number(value) and quantity_ok:
                return value, call
    match = PUBLIC_REF.fullmatch(expression)
    if role not in EVIDENCE_ROLES and match:
        constants = metadata.get("scalar_constants", {})
        entry = constants.get(match[1]) if isinstance(constants, dict) else None
        if (isinstance(entry, dict) and set(entry) == {"role", "value"}
                and entry["role"] == role and finite_number(entry["value"])):
            return entry["value"], None
    raise ValueError("scalar source must name an earlier successful declared result or a public constant of the required role")


def resolve_scalars(tool: ToolContract, args: dict, tools: dict[str, ToolContract], calls: list[ToolCallRecord],
                    scope: Scope, before: int, metadata: dict) -> tuple[dict, list[Binding]]:
    resolved, bindings = dict(args), []
    for name, role in tool.scalar_flow.inputs.items():
        expression = args.get(name)
        if not isinstance(expression, str):
            continue
        value, _ = scalar_source(expression, role, tools, calls, scope, before, metadata)
        resolved[name] = value
        bindings.append(Binding(arg=name, llm_value=expression, bound_value=value, source=expression))
    return resolved, bindings
