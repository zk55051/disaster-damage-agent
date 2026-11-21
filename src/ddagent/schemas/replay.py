"""Replay, environment and run index contracts (02 §6.3–§6.5)."""

from typing import Any, Literal

from ddagent.schemas.common import (
    AttemptId,
    CallId,
    Client,
    FixedModel,
    Group,
    NonNegativeInt,
    Profile,
    Record,
    RunId,
    Scope,
    Seconds,
    Sha256,
    State,
    SubmittedBy,
    TaskId,
    UtcTimestamp,
    Verdict,
)


class EnvSnapshot(Record):
    ddagent_git_commit: str
    ddagent_dirty: bool
    dora_commit: str
    dora_inference_patch: Literal["none", "batch1"]
    python: str
    platform: str
    torch: str | None
    cuda: str | None
    driver: str | None
    gpu_name: str | None
    checkpoints: dict[str, Sha256]
    pip_freeze_sha256: Sha256
    gateway_config_sha256: Sha256
    contracts_sha256: Sha256
    whitelist_sha256: Sha256
    runtime_prompts_sha256: Sha256
    preregistration_sha256: Sha256 | None


class FinalAnswer(FixedModel):
    answer: dict[str, Any]
    evidence: dict[str, Any] | None
    verdict: Verdict
    submitted_by: SubmittedBy
    answer_resolved: dict[str, Any]


class ReplayCounts(FixedModel):
    calls: NonNegativeInt
    rejected: NonNegativeInt
    failed: NonNegativeInt
    replayed: NonNegativeInt
    cache_hits: NonNegativeInt
    rewrites: NonNegativeInt
    shadow_violations: NonNegativeInt


class ReplayTiming(FixedModel):
    created_at: UtcTimestamp
    closed_at: UtcTimestamp
    wall_s: Seconds
    tool_s: Seconds
    lock_wait_s: Seconds


class ReplayResources(FixedModel):
    peak_vram_mb: float | None
    peak_rss_mb: float | None


class LlmUsage(FixedModel):
    # 02 §6.3: AgentArts records only the portion the platform supplies.
    model: str | None = None
    base_url_host: str | None = None
    temperature: float | None = None
    max_tokens: NonNegativeInt | None = None
    prompt_sha256: Sha256 | None = None
    turns: NonNegativeInt | None = None
    prompt_tokens: NonNegativeInt | None = None
    completion_tokens: NonNegativeInt | None = None
    cost_estimate: float | None = None
    currency: str | None = None


class ReplayLevels(FixedModel):
    L1: bool
    # 00 §6.6: L2/L3 may later be run; retain a bool result or not_run.
    L2: bool | Literal["not_run"]
    L3: bool | Literal["not_run"]


class ReplayRecord(Record):
    scope: Scope
    group: Group
    profile: Profile
    client: Client
    state: State
    close_reason: str
    public_task_sha256: Sha256
    calls: list[CallId]
    # Sessions may close/expire/abort without any submitted answer (01 §5.1).
    final: FinalAnswer | None
    counts: ReplayCounts
    timing: ReplayTiming
    resources: ReplayResources
    llm: LlmUsage
    env: EnvSnapshot
    replay_levels: ReplayLevels


class RunIndexLine(Record):
    run_id: RunId
    task_id: TaskId
    attempt_id: AttemptId
    group: Group
    client: Client
    state: State
    wall_s: Seconds
    n_calls: NonNegativeInt
    n_rejected: NonNegativeInt
    n_failed: NonNegativeInt
    submitted_by: SubmittedBy | None
    verdict: Verdict | None
    closed_at: UtcTimestamp
