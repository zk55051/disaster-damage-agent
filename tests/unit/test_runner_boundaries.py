"""Exact request-time boundary and local ledger path identity."""

import importlib
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from starlette.applications import Starlette

from ddagent.agent.llm import LLMResponse
from ddagent.agent.loop import RunnerConfig, run_one, runner_directory
from ddagent.agent.mcp_client import AdminClient
from ddagent.config import load_llm
from ddagent.gateway.admin import routes
from ddagent.gateway.sessions import NewSession
from ddagent.timeutil import parse_iso

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.anyio
@pytest.mark.parametrize("remaining,expected", [(119.999, 0), (120, 1), (120.001, 1)])
async def test_120_second_boundary(gateway_case, monkeypatch, remaining, expected):
    c = gateway_case
    cfg = load_llm(ROOT / "configs/llm.example.yaml")
    app = Starlette(routes=routes(c.store))
    module = importlib.import_module("ddagent.agent.loop")
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: 0.))
    class Model:
        count = 0
        async def complete(self, messages, tools, *, deadline):
            self.count += 1
            assert deadline == remaining
            return LLMResponse(content='<Answer>{"area":null}</Answer>')
    class Gateway:
        token = ""
        async def list_tools(self):
            return []
    model = Model()
    async with AdminClient("http://synthetic", "synthetic", transport=httpx.ASGITransport(app=app)) as admin:
        original = admin.new_session
        async def create(**kwargs):
            result = await original(**kwargs)
            now = parse_iso(result["deadline_at"]) - timedelta(seconds=remaining)
            monkeypatch.setattr(module, "datetime", SimpleNamespace(now=lambda zone: now))
            return result
        admin.new_session = create
        out = await run_one("synthetic_0_task0", "G2", "boundary", "dev", model, Gateway(), admin,
                            RunnerConfig(cfg, c.paths.runs_root))
    assert model.count == out.turns == expected
    assert (out.runner_dir / "transcript.jsonl").exists()


@pytest.mark.anyio
async def test_runner_rejects_redirected_scope_and_runner_directory(gateway_case, directory_alias, tmp_path):
    c = gateway_case
    state, _ = await c.store.create(NewSession(run_id="scope", task_id="synthetic_0_task0", group="G2"))
    cfg = RunnerConfig(load_llm(ROOT / "configs/llm.example.yaml"), c.paths.runs_root)
    path = c.store.directory(state) / "runner"
    outside = tmp_path / "outside"
    outside.mkdir()
    directory_alias(path, outside)
    with pytest.raises(ValueError, match="link|identity|redirected"):
        runner_directory(cfg, state)
    assert not list(outside.iterdir())
