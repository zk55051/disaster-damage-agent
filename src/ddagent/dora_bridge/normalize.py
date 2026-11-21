"""Copied from dora/agent/mcp_tools.py L50–66, commit 0463254; Apache-2.0."""

# Copyright 2026 The DORA Authors. Licensed under Apache-2.0;
# see third_party/DORA/LICENSE. This copy retains the original behavior.

import json
from typing import Any


def normalize_tool_arguments(value: Any) -> Any:
    """Recursively turn JSON-stringified list/dict arguments back into native values."""
    if isinstance(value, str):
        stripped = value.strip()
        if (stripped.startswith("[") and stripped.endswith("]")) or (stripped.startswith("{") and stripped.endswith("}")):
            try:
                return normalize_tool_arguments(json.loads(stripped))
            except (TypeError, ValueError):
                return value
        return value
    if isinstance(value, list):
        return [normalize_tool_arguments(v) for v in value]
    if isinstance(value, tuple):
        return tuple(normalize_tool_arguments(v) for v in value)
    if isinstance(value, dict):
        return {k: normalize_tool_arguments(v) for k, v in value.items()}
    return value
