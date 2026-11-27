"""Single-user, sequential-tool local runner (01 §5.3)."""

import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import anyio

from ddagent.agent.dora_compat import extract_answer
from ddagent.agent.llm import LLMDeadline, LLMError, LLMRetryExhausted, validate_config
from ddagent.agent.mcp_client import AdminError
from ddagent.agent.prompts import RUNTIME, render_user_message, rendered_sha256
from ddagent.config import LLMConfig
from ddagent.hashing import canonical_json
from ddagent.ids import call_id
from ddagent.ledger import store as disk
from ddagent.schemas.session import Session
from ddagent.timeutil import parse_iso, utc_now_iso


@dataclass
class RunnerConfig:
    llm: LLMConfig
    runs_root: Path
    template_dir: Path = RUNTIME
    secret_envs: tuple[str, ...] = ("DDA_AGENT_TOKEN", "DDA_ADMIN_TOKEN", "DDA_SIGNING_SECRET")
    preregistration: dict | None = None


@dataclass
class RunOutcome:
    session: str
    run_id: str
    task_id: str
    attempt_id: str
    state: str
    reason: str
    turns: int
    runner_dir: Path
    usage: dict


class Usage:
    """Sum only reported counters; retain coverage alongside the frozen summary."""

    def __init__(self):
        self.sums = {"prompt_tokens": 0, "completion_tokens": 0}
        self.reported = dict.fromkeys(self.sums, 0)
        self.responses = 0
        self.attempts = 0
        self.failed_turns = 0

    def add(self, response):
        self.responses += 1
        self.attempts += response.attempts
        for key in self.sums:
            value = (response.usage or {}).get(key)
            if type(value) is int and value >= 0:
                self.sums[key] += value
                self.reported[key] += 1

    def summary(self, cfg: LLMConfig, prompt_hash: str, turns: int) -> dict:
        counters = {key: value if self.reported[key] else None for key, value in self.sums.items()}
        # An estimate is possible only when every successful response supplied
        # both counters. Partial known totals are preserved, never extrapolated.
        complete = (self.responses > 0 and self.failed_turns == 0
                    and all(n == self.responses for n in self.reported.values()))
        cost = ((self.sums["prompt_tokens"] * cfg.pricing.prompt_per_1k_tokens
                 + self.sums["completion_tokens"] * cfg.pricing.completion_per_1k_tokens) / 1000
                if complete else None)
        return dict(model=cfg.model, base_url_host=urlsplit(cfg.base_url).hostname,
            temperature=cfg.temperature, max_tokens=cfg.max_tokens, prompt_sha256=prompt_hash, turns=turns,
            **counters, cost_estimate=cost, currency=cfg.pricing.currency)

    def coverage(self) -> dict:
        return dict(responses=self.responses, responses_with_counter=self.reported,
                    http_attempts=self.attempts, failed_turns=self.failed_turns,
                    basis="reported usage only; unreported tokens and charges are unknown")


def runner_directory(cfg: RunnerConfig, session: Session) -> Path:
    """Bind writes to the admin-confirmed scope and its existing local ledger."""
    root = cfg.runs_root.absolute()
    directory = disk.child(root, session.run_id, session.task_id, session.attempt_id)
    saved = Session.model_validate_json(disk.child(directory, "session.json").read_text(encoding="utf-8"))
    fields = ("session", "run_id", "task_id", "attempt_id", "group", "client", "public_task_sha256")
    if any(getattr(saved, field) != getattr(session, field) for field in fields):
        raise ValueError("runner local ledger does not match admin scope")
    target = disk.child(directory, "runner")
    target.mkdir(exist_ok=False)
    return target


async def run_one(task_id: str, group: str, run_id: str, split: str, llm, gw, admin,
                  cfg: RunnerConfig) -> RunOutcome:
    validate_config(cfg.llm)
    if group not in {"G1", "G2", "G3"} or split not in {"dev", "test"}:
        raise ValueError("unsupported runner group or split")
    return await run_managed(task_id, group, run_id, split, llm, gw, admin, cfg)


async def run_managed(task_id: str, group: str, run_id: str, split: str, llm, gw, admin,
                      cfg: RunnerConfig, *, workflow=None) -> RunOutcome:
    """Shared scope, redaction, accounting and close for local G0–G3 runners."""
    validate_config(cfg.llm)
    if split not in {"dev", "test"} or group not in {"G0", "G1", "G2", "G3"}:
        raise ValueError("unsupported runner group or split")
    if (group == "G0") != (workflow is not None):
        raise ValueError("G0 requires its fixed workflow")
    selection = ({"preregistration": cfg.preregistration["path"],
                  "preregistration_sha256": cfg.preregistration["sha256"]} if cfg.preregistration else {})
    info = await admin.new_session(run_id=run_id, task_id=task_id, group=group, split=split, **selection)
    token = info["session"]
    directory = None
    messages, turns, accepted = [], 0, False
    last_submit_call_id = None
    usage = Usage()
    redactions = []
    prompt_hash, reason = None, "done"
    secrets = [os.environ.get(name, "") for name in (*cfg.secret_envs, cfg.llm.api_key_env)]
    # Custom token environment names are allowed; never serialize client objects.
    secrets += [getattr(gw, "token", ""),
                admin.http.headers.get("Authorization", "").removeprefix("Bearer ")]

    def redact(value):
        if isinstance(value, str):
            for secret in secrets:
                if secret:
                    value = value.replace(secret, "[redacted]")
            return value
        if isinstance(value, list):
            return [redact(item) for item in value]
        if isinstance(value, dict):
            return {redact(key): redact(item) for key, item in value.items()}
        return value

    async def write(name, value, *, append=False):
        if directory is not None:
            action = disk.append_jsonl if append else disk.write_json
            await anyio.to_thread.run_sync(action, disk.child(directory, name), redact(value))

    try:
        if cfg.preregistration is not None and info.get("preregistration") != cfg.preregistration:
            raise ValueError("admin registration binding mismatch")
        state = await admin.confirmed_session(token)
        if ((state.run_id, state.task_id, state.group, state.client) !=
                (run_id, task_id, group, "local_runner") or state.attempt_id != info["attempt_id"]
                or state.deadline_at != info["deadline_at"] or info["context"]["task_id"] != task_id):
            raise ValueError("admin session scope mismatch")
        directory = await anyio.to_thread.run_sync(runner_directory, cfg, state)
        if info.get("preregistration") is not None:
            await write("preregistration.json", info["preregistration"])
        await anyio.to_thread.run_sync(disk.write_bytes, disk.child(directory, "transcript.jsonl"), b"")
        prompt = (workflow.prompt(info["context"], cfg.template_dir) if workflow else
                  render_user_message(info["context"], token, template_dir=cfg.template_dir))
        prompt = redact(prompt)
        prompt_hash = rendered_sha256(prompt)
        messages.append({"role": "user", "content": prompt})
        await write("messages.json", messages)
        # Translate the absolute UTC deadline once to a monotonic deadline.
        deadline = time.monotonic() + (parse_iso(state.deadline_at) - datetime.now(UTC)).total_seconds()
        if workflow is not None:
            reason = await workflow.drive(info["context"], token, llm, gw, cfg, deadline,
                                          messages, usage, write, redact)
            turns = workflow.turns
        else:
            tools = await gw.list_tools()
            for _ in range(cfg.llm.max_llm_turns):
                if accepted:
                    break
                remaining = deadline - time.monotonic()
                if remaining < cfg.llm.request_timeout_s:
                    reason = "deadline"
                    break
                turns += 1
                row = {"at": utc_now_iso(), "turn": turns, "latency_s": 0., "usage": None,
                       "tool_calls": [], "errors": []}
                try:
                    with anyio.fail_after(remaining):
                        response = await llm.complete(messages, tools, deadline=deadline)
                    row.update(latency_s=response.latency_s, usage=response.usage,
                               raw_finish_reason=response.raw_finish_reason, attempts=response.attempts)
                    row["errors"] = list(response.errors)
                    usage.add(response)
                    assistant = {"role": "assistant", "content": response.content}
                    # With tools, DeepSeek requires every earlier assistant's
                    # reasoning_content, including empty text and final turns.
                    # Keep history intact; write() still redacts persisted secrets.
                    if response.reasoning_content is not None:
                        assistant["reasoning_content"] = response.reasoning_content
                    if response.tool_calls:
                        assistant["tool_calls"] = [{"id": call.id, "type": "function", "function": {
                            "name": call.name, "arguments": call.arguments_json}} for call in response.tool_calls]
                    messages.append(assistant)
                    for call in response.tool_calls:
                        item = {"id": call.id, "name": call.name, "error": None}
                        row["tool_calls"].append(item)
                        try:
                            args = json.loads(call.arguments_json)
                        except (ValueError, TypeError):
                            args = None
                        # Invalid JSON cannot be passed through MCP's object-only
                        # arguments field. Record a content error with its call id.
                        if not isinstance(args, dict):
                            observation, text = {}, canonical_json({"runner_error": "tool arguments must be a JSON object"})
                            item["error"] = "invalid_arguments"
                        elif args.get("session") != token:
                            observation, text = {}, canonical_json({"runner_error": "tool session must match this task"})
                            item["error"] = "session_mismatch"
                        else:
                            public_args = redact(args)
                            public_name = redact(call.name)
                            if public_args != args:
                                item["credentials_redacted"] = True
                                redactions.append({"channel": "tool_arguments", "tool_call_id": call.id})
                            if public_name != call.name:
                                redactions.append({"channel": "tool_name", "tool_call_id": call.id})
                            observation, text = await gw.call(public_name, public_args)
                            item["error"] = (observation.get("error") or {}).get("code")
                            if call.name == "task_submit_answer" and observation.get("status") == "ok":
                                verdict = observation.get("result", {}).get("verdict")
                                step = observation.get("step")
                                # A normal submit receipt is durable before its
                                # Observation. Invalid JSON/session/P1/S0 calls
                                # never replace the last persisted source.
                                if (verdict in {"rejected", "accepted", "accepted_unverified"}
                                        and type(step) is int and step >= 0):
                                    last_submit_call_id = call_id(step)
                                if verdict in {"accepted", "accepted_unverified"}:
                                    accepted = True
                        # Complete the whole assistant batch, including E-11 after
                        # submission. The next iteration exits before another LLM.
                        messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
                except LLMDeadline as exc:
                    row.update(latency_s=exc.latency_s, attempts=exc.attempts, errors=exc.errors + ["deadline"])
                    usage.attempts += exc.attempts
                    usage.failed_turns += 1
                    reason = "deadline"
                except LLMError as exc:
                    row.update(latency_s=exc.latency_s, attempts=exc.attempts, errors=exc.errors or [exc.code])
                    usage.attempts += exc.attempts
                    usage.failed_turns += 1
                    reason = "infra_aborted" if isinstance(exc, LLMRetryExhausted) else "aborted"
                except TimeoutError:
                    row["errors"].append("deadline")
                    usage.failed_turns += 1
                    reason = "deadline"
                except Exception:
                    row["errors"].append("runner_infrastructure")
                    reason = "infra_aborted"
                finally:
                    await write("transcript.jsonl", row, append=True)
                    await write("messages.json", messages)
                if reason != "done" or not response.tool_calls:
                    break
        state = await admin.confirmed_session(token)
        accepted = state.submitted_by == "agent" and state.state in {"submitted", "closed"}
        if state.state == "infra_aborted":
            reason = "infra_aborted"
        if state.state == "expired" and reason != "infra_aborted":
            reason = "deadline"
        if not accepted and state.state == "open" and reason != "infra_aborted" and workflow is None:
            try:
                if last_submit_call_id is not None:
                    strategy = "fallback_from_last_submit"
                    receipt = await admin.fallback_submit(token, strategy=strategy, source_call_id=last_submit_call_id)
                    provenance = receipt.get("fallback_provenance")
                    if (not isinstance(provenance, dict) or provenance.get("strategy") != strategy
                            or provenance.get("source_call_id") != last_submit_call_id):
                        raise ValueError("fallback source receipt is missing or inconsistent")
                    await write("fallback_selection.json", provenance)
                else:
                    ai = [SimpleNamespace(type="ai", content=m["content"]) for m in messages if m["role"] == "assistant"]
                    answer = extract_answer(ai)
                    raw = next((m["content"] or "" for m in reversed(messages)
                                if m["role"] == "assistant" and "<Answer>" in (m["content"] or "")
                                and "</Answer>" in m["content"]), None)
                    if raw is None:
                        raw = next((m["content"] or "" for m in reversed(messages) if m["role"] == "assistant"), "")
                    payload = {"answer": answer if isinstance(answer, dict) else {}, "raw_text": raw}
                    public_payload = redact(payload)
                    if public_payload != payload:
                        redactions.append({"channel": "fallback"})
                    await admin.fallback_submit(token, **public_payload)
            except AdminError as exc:
                # Deadline may pass between GET and fallback; it is a normal
                # budget outcome, not a new infrastructure failure.
                if exc.status_code != 409:
                    raise
                latest = await admin.confirmed_session(token)
                if latest.state == "expired":
                    reason = "deadline"
                elif latest.submitted_by != "agent":
                    raise
    except LLMDeadline:
        # A fixed workflow can exhaust the same absolute session budget while
        # waiting for MCP, before/after its slot call. It is not an infra retry.
        reason = "deadline"
    except Exception:
        # Errors from SDK/HTTP/files may embed credentials. Type/body/headers
        # never enter persisted diagnostics; close still runs in the finally.
        reason = "infra_aborted"
        try:
            await write("transcript.jsonl", {"at": utc_now_iso(), "turn": turns,
                "latency_s": 0., "usage": None, "tool_calls": [], "errors": ["runner_infrastructure"]}, append=True)
        except OSError:
            # Final usage delivery and close must still be attempted.
            pass
    finally:
        if workflow is not None:
            turns = workflow.turns
        summary = usage.summary(cfg.llm, prompt_hash, turns)
        finalization_failed = False
        try:
            await write("messages.json", messages)
            await write("usage.json", {**summary, "coverage": usage.coverage(), "redactions": redactions})
        except Exception:
            reason, finalization_failed = "infra_aborted", True
        try:
            # A runner file failure must not discard known usage that can
            # still be supplied to the gateway before its first close.
            await admin.llm_usage(token, redact(summary))
        except Exception:
            reason, finalization_failed = "infra_aborted", True
        finally:
            # Usage must be supplied before the gateway builds ReplayRecord.
            closed = await admin.close(token, reason=reason)
    if finalization_failed:
        raise RuntimeError("runner finalization failed")
    if directory is None:
        raise RuntimeError("runner scope could not be bound")
    return RunOutcome(token, run_id, task_id, info["attempt_id"], closed["state"], reason,
                      turns, directory, summary)
