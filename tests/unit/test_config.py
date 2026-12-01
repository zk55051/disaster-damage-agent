"""Validate every configuration example and safe environment expansion."""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from ddagent.config import (
    ConfigError,
    load_agentarts,
    load_exp_plan,
    load_gateway,
    load_llm,
    load_paths,
)
from ddagent.contracts.merge import load_overrides

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = [
    ("paths.example.yaml", load_paths),
    ("gateway.example.yaml", load_gateway),
    ("gateway.product.example.yaml", load_gateway),
    ("llm.example.yaml", load_llm),
    ("llm.product.maas.example.yaml", load_llm),
    ("agentarts.example.yaml", load_agentarts),
    ("exp_plan_1126.example.yaml", load_exp_plan),
    ("tool_contracts.cpu_v2.overrides.example.yaml", load_overrides),
    ("tool_contracts.scalar_v2.overrides.example.yaml", load_overrides),
    ("tool_contracts.chart_v2.overrides.example.yaml", load_overrides),
    ("tool_contracts.spatial_stats_v2.overrides.example.yaml", load_overrides),
    ("tool_contracts.coordinate_v2.overrides.example.yaml", load_overrides),
    ("tool_contracts.vector_analysis_v2.overrides.example.yaml", load_overrides),
    ("tool_contracts.measurement_v2.overrides.example.yaml", load_overrides),
]


def write_config(tmp_path, name, mutate):
    raw = yaml.safe_load((ROOT / "configs" / name).read_text(encoding="utf-8"))
    mutate(raw)
    target = tmp_path / name
    target.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return target


@pytest.mark.parametrize(("name", "loader"), EXAMPLES)
def test_load_all_examples(name, loader, monkeypatch):
    monkeypatch.setenv("DDA_AGENTARTS_TOKEN", "synthetic-token")
    config = loader(ROOT / "configs" / name)
    assert config.model_dump()
    if name == "gateway.example.yaml":
        assert config.auth.agent_token_env == "DDA_AGENT_TOKEN"
        assert config.profiles.replay.answer == "off"
    if name == "agentarts.example.yaml":
        assert config.headers["<Auth-Header-Name>"] == "synthetic-token"


def test_examples_inventory_covers_every_example():
    assert {path.name for path in (ROOT / "configs").glob("*.example.yaml")} == {name for name, _ in EXAMPLES}


def test_expand_environment_after_yaml_parse(tmp_path, monkeypatch):
    # A value containing quotes, YAML syntax and another ${...} is literal data.
    value = 'quote"\nadmin_allow_remote: true\n${DO_NOT_EXPAND}'
    monkeypatch.setenv("SYNTH_TOKEN", value)
    path = write_config(
        tmp_path,
        "agentarts.example.yaml",
        lambda raw: raw["headers"].update({"X-Test": "pre-${SYNTH_TOKEN}-post"}),
    )
    monkeypatch.setenv("DDA_AGENTARTS_TOKEN", "synthetic")
    assert load_agentarts(path).headers["X-Test"] == f"pre-{value}-post"


@pytest.mark.parametrize("empty", [False, True])
def test_environment_defaults(tmp_path, monkeypatch, empty):
    monkeypatch.delenv("SYNTH_MODEL", raising=False)
    if empty:
        monkeypatch.setenv("SYNTH_MODEL", "")
    path = write_config(
        tmp_path, "llm.example.yaml", lambda raw: raw.update({"model": "${SYNTH_MODEL:-fallback}"})
    )
    assert load_llm(path).model == "fallback"
    monkeypatch.setenv("SYNTH_MODEL", "configured")
    assert load_llm(path).model == "configured"


def test_missing_variable_error_has_only_name(tmp_path, monkeypatch):
    monkeypatch.delenv("SYNTH_MISSING", raising=False)
    path = write_config(
        tmp_path, "llm.example.yaml", lambda raw: raw.update({"model": "secret-prefix-${SYNTH_MISSING}"})
    )
    with pytest.raises(ConfigError) as exc:
        load_llm(path)
    assert str(exc.value) == "Missing required environment variable: SYNTH_MISSING"


@pytest.mark.parametrize(("name", "loader"), EXAMPLES)
def test_extra_top_level_field_forbidden(tmp_path, monkeypatch, name, loader):
    monkeypatch.setenv("DDA_AGENTARTS_TOKEN", "synthetic")
    path = write_config(tmp_path, name, lambda raw: raw.update({"typo": "secret-value"}))
    with pytest.raises(ValidationError) as exc:
        loader(path)
    assert exc.value.errors()[0]["type"] == "extra_forbidden"
    assert "secret-value" not in str(exc.value)


@pytest.mark.parametrize(
    "nested",
    [
        "server",
        "auth",
        "bridge",
        "budgets",
        "profiles",
        "group_profiles",
        "cache",
        "demo",
        "monitor",
        "logging",
    ],
)
def test_gateway_nested_extra_forbidden(tmp_path, nested):
    path = write_config(tmp_path, "gateway.example.yaml", lambda raw: raw[nested].update({"typo": True}))
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        load_gateway(path)


def test_open_mappings_accept_arbitrary_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("DDA_AGENTARTS_TOKEN", "synthetic")
    agentarts = write_config(
        tmp_path, "agentarts.example.yaml", lambda raw: raw["headers"].update({"X-Custom": "ok"})
    )
    assert load_agentarts(agentarts).headers["X-Custom"] == "ok"
    llm = write_config(
        tmp_path, "llm.example.yaml", lambda raw: raw["extra_body"].update({"custom": {"value": 1}})
    )
    assert load_llm(llm).extra_body == {"custom": {"value": 1}}


@pytest.mark.parametrize(
    "content", ["- list\n", "null\n", "x: [broken\n", "x: !!python/object:builtins.object {}\n"]
)
def test_invalid_yaml_or_nonmapping(tmp_path, content):
    path = tmp_path / "invalid.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_paths(path)
