import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from ddagent.agent.llm import LLMClient, LLMError, LLMResponse
from ddagent.product.maas import DEEPSEEK, ONE_YUAN, PANGU, BudgetedMaaS, model_config


def entries(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT model,debit,input_tokens,output_tokens FROM requests ORDER BY id").fetchall()


@pytest.fixture(autouse=True)
def offline_key(monkeypatch):
    monkeypatch.setenv("DDA_MAAS_API_KEY", "unit-test-fixture")


@pytest.mark.anyio
async def test_independent_models_contend_for_shared_allowance(tmp_path):
    ledger = tmp_path / "cost.sqlite"
    barrier = Barrier(2)
    async with (BudgetedMaaS(model_config(PANGU), ledger) as pangu,
                BudgetedMaaS(model_config(DEEPSEEK), ledger) as deepseek):
        # The remaining allowance covers either request separately, but cannot cover both.
        deepseek.reserve(380_000)
        remaining = ONE_YUAN - entries(ledger)[0][1]
        pangu_debit = 250_000 * 8 + pangu.cfg.max_tokens * 32
        deepseek_debit = 100_000 * 20 + deepseek.cfg.max_tokens * 80
        assert max(pangu_debit, deepseek_debit) <= remaining < pangu_debit + deepseek_debit

        def compete(client, tokens):
            barrier.wait(timeout=5)
            try:
                return client.reserve(tokens)
            except LLMError as exc:
                return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(compete, pangu, 250_000), pool.submit(compete, deepseek, 100_000)]
            results = [f.result(timeout=8) for f in calls]
    assert sorted(map(str, results)) == ["2", "n18_budget_limit"]
    rows = entries(ledger)
    assert len(rows) == 2 and sum(row[1] for row in rows) <= ONE_YUAN
    assert rows[1][1] == {PANGU: pangu_debit, DEEPSEEK: deepseek_debit}[rows[1][0]]


@pytest.mark.anyio
@pytest.mark.parametrize(("model", "expected"), [(PANGU, 201 * 8 + 57 * 32), (DEEPSEEK, 201 * 20 + 57 * 80)])
async def test_reported_usage_settles_only_its_reservation(tmp_path, monkeypatch, model, expected):
    ledger = tmp_path / "cost.sqlite"

    async def provider(self, messages, tools, *, deadline):
        assert len(entries(ledger)) == 2
        return LLMResponse(usage={"prompt_tokens": 201, "completion_tokens": 57, "total_tokens": 258})

    monkeypatch.setattr(LLMClient, "complete", provider)
    async with BudgetedMaaS(model_config(model), ledger) as client:
        client.reserve(301)
        prior = entries(ledger)[0]
        response = await client.complete([{"role": "user", "content": "生成报告"}], [])
    assert response.usage["total_tokens"] == 258
    assert entries(ledger) == [prior, (model, expected, 201, 57)]


@pytest.mark.anyio
@pytest.mark.parametrize("usage", [None, {}, {"prompt_tokens": 3}, {"prompt_tokens": True, "completion_tokens": 1},
                                   {"prompt_tokens": 2, "completion_tokens": -1}, "network"])
async def test_unknown_usage_or_connection_failure_retains_entire_debit(tmp_path, monkeypatch, usage):
    ledger = tmp_path / "cost.sqlite"
    initial = []

    async def provider(self, messages, tools, *, deadline):
        initial.extend(entries(ledger))
        if usage == "network":
            raise LLMError("connection")
        return LLMResponse(usage=usage)

    monkeypatch.setattr(LLMClient, "complete", provider)
    async with BudgetedMaaS(model_config(PANGU), ledger) as client:
        if usage == "network":
            with pytest.raises(LLMError, match="connection"):
                await client.complete([], [])
        else:
            await client.complete([], [])
    assert len(initial) == 1 and initial[0][1] > 0 and initial[0][2:] == (None, None)
    assert entries(ledger) == initial


@pytest.mark.anyio
async def test_exhausted_allowance_rejects_before_transport_even_after_reopening(tmp_path, monkeypatch):
    ledger = tmp_path / "cost.sqlite"

    async def forbidden_transport(*args, **kwargs):
        pytest.fail("an over-budget request reached the model transport")

    monkeypatch.setattr(LLMClient, "complete", forbidden_transport)
    async with BudgetedMaaS(model_config(PANGU), ledger) as first:
        first.reserve((ONE_YUAN - first.cfg.max_tokens * 32) // 8)
    before = entries(ledger)
    assert before[0][1] == ONE_YUAN
    async with BudgetedMaaS(model_config(DEEPSEEK), ledger) as restarted:
        with pytest.raises(LLMError, match="n18_budget_limit"):
            await restarted.complete([{"role": "user", "content": "继续"}], [])
    assert entries(ledger) == before
