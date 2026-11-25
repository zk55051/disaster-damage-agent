"""N04 transport settings: safe defaults and rejected combinations."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from ddagent.config import MCPConfig, MCPTransportConfig, load_gateway

REPO = Path(__file__).resolve().parents[2]


def test_defaults_refuse_get_stream_and_keep_sessions():
    transport = MCPConfig().transport
    assert transport.get_stream is False and transport.stateless is False
    assert transport.session_idle_timeout_s == 1800
    example = load_gateway(REPO / "configs/gateway.example.yaml").mcp.transport
    assert example == transport


def test_stateless_requires_null_idle_timeout():
    assert MCPTransportConfig(stateless=True, session_idle_timeout_s=None).stateless
    with pytest.raises(ValidationError, match="session_idle_timeout_s: null"):
        MCPTransportConfig(stateless=True)


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_idle_timeout_must_be_positive_and_finite(value):
    with pytest.raises(ValidationError):
        MCPTransportConfig(session_idle_timeout_s=value)


@pytest.mark.parametrize("raw", [{"get_stream": "false"}, {"stateless": 1}, {"unknown": True}])
def test_strict_types_and_unknown_keys(raw):
    with pytest.raises(ValidationError):
        MCPTransportConfig(**raw)
