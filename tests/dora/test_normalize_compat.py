"""Copied normalization must agree with the real pinned function."""

import pytest

from ddagent.dora_bridge.normalize import normalize_tool_arguments

pytestmark = pytest.mark.dora


@pytest.mark.parametrize("value", [None, 7, True, "  ordinary  ", "null", "false", "[broken]", "{bad}",
                                   " [1, 2, 3] ", '{"a":"[1,2]"}', ["[3]", {"b": "{}"}],
                                   ("[3]", '["{\\"a\\":1}"]'), {"classes": "[2,3]", "p": "file.png"}])
def test_normalize_matches_real(value):
    from dora.agent.mcp_tools import normalize_tool_arguments as real

    assert normalize_tool_arguments(value) == real(value)
