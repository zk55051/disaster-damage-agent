"""读取 YAML 配置，展开 `${ENV}`，校验为 pydantic 模型。"""

import math
import os
import re
from pathlib import Path
from typing import Any, Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StrictBool, model_validator


class ConfigError(ValueError):
    """A configuration loading failure with no environment values attached."""


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class PathsConfig(ConfigModel):
    data_full: Path
    data_public: Path
    gold_root: Path
    public_tasks: Path
    runs_root: Path
    cache_root: Path
    bridge_tmp: Path
    eval_root: Path
    artifacts: Path
    event_split: Path
    preregistration: Path


class ServerConfig(ConfigModel):
    host: str
    port: int
    public_base_url: str


class AuthConfig(ConfigModel):
    agent_token_env: str
    admin_token_env: str
    signing_secret_env: str
    admin_allow_remote: bool
    signed_url_ttl_s: int


class BridgeConfig(ConfigModel):
    mode: Literal["persistent", "per_call"]
    servers: list[str]
    cuda_visible_devices: str
    step_timeout_s: float
    mtime_tolerance_s: float
    warmup: bool


class BudgetsConfig(ConfigModel):
    session_deadline_s: float
    answer_retries: int
    max_args_bytes: int


PreCheck = Literal["P2", "P3", "P4", "P5", "P6", "P7", "P8"]


class ProfileConfig(ConfigModel):
    pre_enforce: list[PreCheck]
    pre_shadow: list[PreCheck]
    answer: Literal["shadow", "enforce", "off"]
    allow_raw_paths: bool


class ProfilesConfig(ConfigModel):
    base: ProfileConfig
    bind: ProfileConfig
    full: ProfileConfig
    replay: ProfileConfig


ProfileName = Literal["base", "bind", "full", "replay"]


class GroupProfilesConfig(ConfigModel):
    G0: ProfileName
    G1: ProfileName
    G2: ProfileName
    G3: ProfileName
    DEMO: ProfileName
    RGOLD: ProfileName


class CacheConfig(ConfigModel):
    enabled: bool


class DemoConfig(ConfigModel):
    enabled: bool
    task_ids: list[str]
    run_id_prefix: str


class ProductConfig(ConfigModel):
    registry_root: Path
    runtime_root: Path
    client: Literal["local_runner", "agentarts_demo"] = "local_runner"
    max_resident_cases: int = Field(default=2, strict=True, ge=1, le=2)


class MonitorConfig(ConfigModel):
    nvml: bool
    sample_ms: int


class LoggingConfig(ConfigModel):
    dir: Path
    level: str


class MCPTransportConfig(ConfigModel):
    """N04: the platform runtime stalled behind a held-open standalone GET SSE stream.

    get_stream=false answers GET /mcp with 405 (allowed by the MCP Streamable
    HTTP spec), so every exchange is a short JSON request/response. Business
    sessions use the tool-level ``session`` argument, never the MCP transport id.
    """

    get_stream: StrictBool = False
    stateless: StrictBool = False
    session_idle_timeout_s: float | None = 1800

    @model_validator(mode="after")
    def idle_timeout_requires_sessions(self):
        if self.stateless and self.session_idle_timeout_s is not None:
            raise ValueError("stateless MCP transport requires session_idle_timeout_s: null")
        if self.session_idle_timeout_s is not None and not (
                math.isfinite(self.session_idle_timeout_s) and self.session_idle_timeout_s > 0):
            raise ValueError("session_idle_timeout_s must be a positive number of seconds")
        return self


class MCPConfig(ConfigModel):
    expose_tools: list[str] | None = None
    schema_profile: Literal["strict", "compat"] = "strict"
    transport: MCPTransportConfig = Field(default_factory=MCPTransportConfig)

    @model_validator(mode="after")
    def unique_aliases(self):
        if self.expose_tools is not None and (
                len(self.expose_tools) != len(set(self.expose_tools)) or
                any(not re.fullmatch(r"[A-Za-z0-9_]{1,128}", name) for name in self.expose_tools)):
            raise ValueError("expose_tools requires unique MCP aliases")
        return self


class GatewayConfig(ConfigModel):
    server: ServerConfig
    auth: AuthConfig
    paths_config: Path
    contracts: Path
    whitelist: Path
    bridge: BridgeConfig
    budgets: BudgetsConfig
    profiles: ProfilesConfig
    group_profiles: GroupProfilesConfig
    cache: CacheConfig
    demo: DemoConfig
    monitor: MonitorConfig
    logging: LoggingConfig
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    # Omitting the opt-in mode preserves the serialized benchmark configuration.
    product: ProductConfig | None = Field(default=None, exclude_if=lambda value: value is None)


class PricingConfig(ConfigModel):
    prompt_per_1k_tokens: float
    completion_per_1k_tokens: float
    currency: str


class LLMConfig(ConfigModel):
    provider: str
    base_url: str
    api_key_env: str
    model: str
    model_version_note: str
    temperature: float
    max_tokens: int
    request_timeout_s: float
    max_retries: int
    retry_backoff_s: list[float]
    max_retry_after_s: float
    max_llm_turns: int
    send_parallel_tool_calls: bool
    extra_body: dict[str, Any]
    pricing: PricingConfig


class SSEConfig(ConfigModel):
    data_prefix: str
    text_field: str
    done_marker: str


class ResponseConfig(ConfigModel):
    mode: Literal["json", "sse"]
    text_path: str
    conversation_id_path: str
    trace_id_path: str
    sse: SSEConfig


class AgentArtsConfig(ConfigModel):
    # Loader metadata is never serialized. Keep placeholder provenance so the
    # client can redact even a custom authentication header/nonstandard env name.
    _header_envs: dict[str, list[str]] = PrivateAttr(default_factory=dict)
    _expanded: bool = PrivateAttr(default=False)
    endpoint: str
    method: str
    headers: dict[str, str]
    body_template: str
    response: ResponseConfig
    new_conversation_per_task: bool
    timeout_s: float
    concurrency: int
    pause_between_s: float
    connect_retries: int


class OrderConfig(ConfigModel):
    shuffle_tasks_per_rep: StrictBool
    interleave_groups: StrictBool
    seed_from_prereg: Literal["order_seed"]

    @model_validator(mode="after")
    def fixed_order(self):
        if not self.shuffle_tasks_per_rep or not self.interleave_groups:
            raise ValueError("task shuffle and group interleave are required")
        return self


class ConcurrencyConfig(ConfigModel):
    sessions: int = Field(strict=True, ge=1, le=4)


class ReferenceConfig(ConfigModel):
    enabled: StrictBool


class RepeatedReferenceConfig(ReferenceConfig):
    reps: int = Field(strict=True, ge=1, le=1)


class ReferencesConfig(ConfigModel):
    rgold: ReferenceConfig
    rref: RepeatedReferenceConfig
    agentarts_g3: RepeatedReferenceConfig


class InfraRetryConfig(ConfigModel):
    max_reruns: int = Field(strict=True, ge=0, le=1)


class ExpPlanConfig(ConfigModel):
    exp_id: str
    split: Literal["dev", "test"]
    task_list: str
    reps: int = Field(strict=True, ge=1, le=3)
    groups: list[Literal["G0", "G1", "G2", "G3"]]
    order: OrderConfig
    concurrency: ConcurrencyConfig
    require_cache_warm: StrictBool
    gateway_url: str
    references: ReferencesConfig
    infra_retry: InfraRetryConfig

    @model_validator(mode="after")
    def boundaries(self):
        from urllib.parse import urlsplit

        from ddagent.ids import validate_run_id

        validate_run_id(self.exp_id)
        for suffix in [*(f"{group}-rep{self.reps}" for group in self.groups), "AA-G3-rep1", "RGOLD", "RREF"]:
            validate_run_id(f"{self.exp_id}-{suffix}")
        if (self.split == "test" and self.reps != 3) or self.reps not in {1, 3}:
            raise ValueError("test requires three repetitions; dev supports one or three")
        url = urlsplit(self.gateway_url)
        if (not self.groups or len(set(self.groups)) != len(self.groups) or
                url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or
                url.query or url.fragment or not self.task_list):
            raise ValueError("invalid experiment groups, task source or gateway URL")
        return self


_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
_Model = TypeVar("_Model", bound=ConfigModel)


def _expand(value: Any) -> Any:
    if isinstance(value, str):

        def replace(match: re.Match[str]) -> str:
            name, default = match.groups()
            current = os.environ.get(name)
            if default is not None and not current:
                return default
            if current is None:
                raise ConfigError(f"Missing required environment variable: {name}")
            return current

        return _ENV.sub(replace, value)
    if isinstance(value, list):
        return [_expand(item) for item in value]
    if isinstance(value, dict):
        return {key: _expand(item) for key, item in value.items()}
    return value


def _load(path: str | Path, model: type[_Model]) -> _Model:
    try:
        with Path(path).open(encoding="utf-8") as stream:
            raw = yaml.safe_load(stream)
    except yaml.YAMLError:
        raise ConfigError("Invalid YAML configuration") from None
    if not isinstance(raw, dict):
        raise ConfigError("Configuration must be a YAML mapping")
    # Expand only after parsing: environment values cannot inject YAML structure.
    parsed = model.model_validate(_expand(raw))
    if isinstance(parsed, AgentArtsConfig):
        parsed._expanded = True
        parsed._header_envs = {key: [match.group(1) for match in _ENV.finditer(value)]
                              for key, value in raw.get("headers", {}).items()}
    return parsed


def load_paths(path: str | Path) -> PathsConfig:
    return _load(path, PathsConfig)


def load_gateway(path: str | Path) -> GatewayConfig:
    return _load(path, GatewayConfig)


def load_llm(path: str | Path) -> LLMConfig:
    return _load(path, LLMConfig)


def load_agentarts(path: str | Path) -> AgentArtsConfig:
    return _load(path, AgentArtsConfig)


def load_exp_plan(path: str | Path) -> ExpPlanConfig:
    return _load(path, ExpPlanConfig)
