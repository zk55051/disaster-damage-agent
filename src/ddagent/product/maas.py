"""Guiyang MaaS dialogue and a durable, shared one-yuan allowance."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from ddagent.agent.llm import LLMClient, LLMError
from ddagent.config import LLMConfig
from ddagent.hashing import canonical_json
from ddagent.timeutil import utc_now_iso

PANGU = "openpangu-2.1-pro"
DEEPSEEK = "deepseek-v4.1-flash-1017"
# Tenths of a micro-yuan per token. Busy-hour, uncached input and output.
RATES = {PANGU: (8, 32), DEEPSEEK: (20, 80)}
ONE_YUAN = 10_000_000


def model_config(model: str) -> LLMConfig:
    prompt, completion = RATES[model]
    return LLMConfig(provider="openai_compatible", api_key_env="DDA_MAAS_API_KEY",
                     model=model, model_version_note="Huawei Cloud MaaS, cn-southwest-2",
                     base_url="https://api.modelarts-maas.com/openai/v1", temperature=0,
                     max_tokens=2048, request_timeout_s=100, max_retries=0, retry_backoff_s=[],
                     max_retry_after_s=0, max_llm_turns=16, send_parallel_tool_calls=False,
                     extra_body={"chat_template_kwargs": {"thinking": False}},
                     pricing={"currency": "CNY", "prompt_per_1k_tokens": prompt / 10_000,
                              "completion_per_1k_tokens": completion / 10_000})


class BudgetedMaaS(LLMClient):
    def __init__(self, cfg: LLMConfig, ledger: Path):
        super().__init__(cfg)
        self.ledger = ledger

    def reserve(self, input_limit: int) -> int:
        in_rate, out_rate = RATES[self.cfg.model]
        debit = input_limit * in_rate + self.cfg.max_tokens * out_rate
        with closing(sqlite3.connect(self.ledger, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY, utc TEXT, model TEXT,"
                       " debit INTEGER, input_tokens INTEGER, output_tokens INTEGER)")
            used, = db.execute("SELECT coalesce(sum(debit),0) FROM requests").fetchone()
            if used + debit > ONE_YUAN:
                raise LLMError("n18_budget_limit")
            return db.execute("INSERT INTO requests(utc,model,debit) VALUES(?,?,?)",
                              (utc_now_iso(), self.cfg.model, debit)).lastrowid

    async def complete(self, messages, tools, *, deadline=None):
        wire_bytes = len(canonical_json([messages, tools]).encode("utf8"))
        # Same upper-bound method as N14. Unreported responses retain their entire reservation.
        allowance = wire_bytes * 2 + 8192 + 64 * (len(messages) + len(tools))
        row = self.reserve(allowance)
        try:
            response = await super().complete(messages, tools, deadline=deadline)
        except LLMError as exc:
            code = exc.code if re.fullmatch(r"http_[1-5]\d\d|timeout|connection|deadline|invalid_reasoning_content",
                                            exc.code) else "provider_error"
            with closing(sqlite3.connect(self.ledger)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS errors (request_id INTEGER PRIMARY KEY, code TEXT)")
                db.execute("INSERT INTO errors VALUES (?,?)", (row, code))
            raise
        usage = response.usage or {}
        prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if type(prompt) is int and type(completion) is int and min(prompt, completion) >= 0:
            in_rate, out_rate = RATES[self.cfg.model]
            with closing(sqlite3.connect(self.ledger)) as db, db:
                db.execute("UPDATE requests SET debit=?,input_tokens=?,output_tokens=? WHERE id=?",
                           (prompt * in_rate + completion * out_rate, prompt, completion, row))
        return response
