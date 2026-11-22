"""G0: one slot prompt (one content retry), then a deterministic MCP chain."""

import json
import math
import time

import anyio

from ddagent.agent.dora_compat import answer_fields_hint
from ddagent.agent.llm import LLMDeadline, LLMError, LLMRetryExhausted
from ddagent.agent.loop import RunnerConfig, RunOutcome, run_managed
from ddagent.agent.prompts import render_literal
from ddagent.pipelines.g0_templates import G0Slots, TemplateFailure, Templates
from ddagent.timeutil import utc_now_iso


def _handles(value):
    if isinstance(value, dict):
        return set().union(*(_handles(v) for v in value.values()), set())
    if isinstance(value, list):
        return set().union(*(_handles(v) for v in value), set())
    return {value} if isinstance(value, str) and value.startswith("@in.") else set()


class FixedWorkflow:
    turns = 0

    def prompt(self, context, template_dir):
        return render_literal((template_dir / "g0_slot_extraction.md").read_text(encoding="utf-8"), {
            "QUESTION": context["question"],
            "CONTEXT": "Sample Metadata:\n" + json.dumps(context["metadata"], ensure_ascii=False, indent=2),
            "ANSWER_FIELDS": answer_fields_hint(context["answer_fields"], context.get("answer_format"))})

    async def drive(self, context, token, llm, gw, cfg, deadline, messages, usage, write, redact):
        try:
            return await self._drive(context, token, llm, gw, cfg, deadline, messages, usage, write, redact)
        except TemplateFailure:
            # A tool/content rejection does not qualify for an infrastructure retry.
            return "aborted"

    async def _drive(self, context, token, llm, gw, cfg, deadline, messages, usage, write, redact):
        await gw.list_tools()

        async def call(alias, **args):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LLMDeadline("deadline")
            try:
                with anyio.fail_after(remaining) as budget:
                    obs, _ = await gw.call(redact(alias), redact({"session": token, **args}))
            except TimeoutError:
                if budget.cancel_called:
                    raise LLMDeadline("deadline") from None
                raise  # A transport's own timeout remains an infrastructure failure.
            await write("workflow.jsonl", {"at": utc_now_iso(), "tool": alias, "observation": obs}, append=True)
            if obs.get("status") != "ok":
                raise TemplateFailure("tool_failed")
            if alias == "task_submit_answer" and obs.get("result", {}).get("verdict") not in {"accepted", "accepted_unverified"}:
                raise TemplateFailure("submission_rejected")
            return obs

        scene = await call("meta_inspect_scene")
        inputs = scene["result"]["inputs"]
        public_handles = _handles(context["metadata"])
        vectors = {r["handle"] for r in inputs if r["role"] == "vector_layer" and r["handle"] in public_handles
                   and r.get("bands") is None and r.get("width") is None and r.get("height") is None}
        slots = None
        # Transport retries live inside llm.complete. A content retry receives
        # byte-identical prompt/history and has its own reported token usage.
        for _ in range(min(2, cfg.llm.max_llm_turns)):
            if deadline - time.monotonic() < cfg.llm.request_timeout_s:
                return "deadline"
            self.turns += 1
            row = {"at": utc_now_iso(), "turn": self.turns, "latency_s": 0., "usage": None,
                   "tool_calls": [], "errors": []}
            try:
                with anyio.fail_after(deadline - time.monotonic()):
                    response = await llm.complete(messages[:1], [], deadline=deadline)
                usage.add(response)
                row.update(latency_s=response.latency_s, usage=response.usage, attempts=response.attempts,
                           raw_finish_reason=response.raw_finish_reason, errors=list(response.errors))
                messages.append({"role": "assistant", "content": redact(response.content)})
                try:
                    if response.tool_calls:
                        raise ValueError("slots must be JSON content")
                    slots = G0Slots.parse(redact(response.content), context["answer_fields"], vectors)
                except (ValueError, TypeError):
                    row["errors"].append("invalid_slots")
            except LLMError as exc:
                usage.attempts += exc.attempts
                usage.failed_turns += 1
                row.update(latency_s=exc.latency_s, attempts=exc.attempts, errors=exc.errors or [exc.code])
                return ("deadline" if isinstance(exc, LLMDeadline) else
                        "infra_aborted" if isinstance(exc, LLMRetryExhausted) else "aborted")
            except TimeoutError:
                usage.failed_turns += 1
                row["errors"].append("deadline")
                return "deadline"
            finally:
                await write("transcript.jsonl", row, append=True)
                await write("messages.json", messages)
            if slots is not None:
                break
        reason = "slot_extraction_failed" if slots is None else "unsupported_template"
        answer = dict.fromkeys(context["answer_fields"])
        evidence = dict.fromkeys(answer, "reason:" + reason)
        if slots is not None and slots.fields:
            try:
                pre = next(r for r in inputs if r["role"] == "pre_image")
                post = next(r for r in inputs if r["role"] == "post_image")
                if pre["modality"] != "optical" or post["modality"] not in {"optical", "sar"}:
                    raise TemplateFailure("unsupported_modality")
                gsd = pre["pixel_size_m"]  # meta exposes declared source GSD, not the mask transform.
                if type(gsd) not in {int, float} or not math.isfinite(gsd) or gsd <= 0:
                    raise TemplateFailure("missing_declared_gsd")
                seg = await call("seg_building_damage_opt_sar" if post["modality"] == "sar" else
                                 "seg_building_damage", pre_image_path=pre["handle"], post_image_path=post["handle"])
                templates = Templates(call, seg["result"]["mask_path"], gsd)
                for name, slot in slots.fields.items():
                    try:
                        answer[name], evidence[name] = await templates.execute(slot)
                    except TemplateFailure as exc:
                        evidence[name] = "reason:" + str(exc)
            except (StopIteration, TemplateFailure) as exc:
                reason = str(exc) if isinstance(exc, TemplateFailure) else "unsupported_modality"
                evidence.update({name: "reason:" + reason for name in slots.fields})
        await call("task_submit_answer", answer=answer, evidence=evidence)
        return "done"


async def run_g0_one(task_id: str, run_id: str, split: str, llm, gw, admin,
                     cfg: RunnerConfig) -> RunOutcome:
    return await run_managed(task_id, "G0", run_id, split, llm, gw, admin, cfg, workflow=FixedWorkflow())
