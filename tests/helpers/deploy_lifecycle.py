"""Fresh-process app readiness: only disk measurement is injected."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import anyio
import httpx

from ddagent.config import load_gateway, load_paths
from ddagent.contracts.loader import load_contracts
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.gateway import app as module
from ddagent.gateway.health import MIN_FREE_BYTES, snapshot
from tests.helpers.gateway_synthetic import setup


async def main(root: Path, mode: str):
    for name, char in (("DDA_AGENT_TOKEN", "a"), ("DDA_ADMIN_TOKEN", "b"), ("DDA_SIGNING_SECRET", "c")):
        os.environ[name] = char * 48
    config = load_gateway(setup(root, 0))
    paths = load_paths(config.paths_config)
    config.bridge.warmup = mode != "disabled"
    bridge = FakeBridge(paths.bridge_tmp, fault={"stub": "synthetic load failure"} if mode == "failed" else None)
    original = snapshot
    module.snapshot = lambda *args: original(*args, disk_usage=lambda _: SimpleNamespace(free=MIN_FREE_BYTES))
    app = module.create_app(config, paths, load_contracts(config.contracts), bridge)
    assert not paths.cache_root.exists() and not paths.runs_root.exists()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://loopback") as client:
            response = await client.get("/healthz")
            body = response.json()
        assert response.status_code == 200 and body["ok"] is (mode != "failed"), body
        assert body["cache"] == {"entries": 0, "ok": True} and body["open_sessions"] == 0
        assert body["warmup"]["status"] == mode
        assert list(paths.cache_root.iterdir()) == [] and list(paths.runs_root.iterdir()) == []
        assert list(paths.bridge_tmp.iterdir()) == []
    assert all(v is False for v in bridge.alive().values())
    print("fresh app readiness passed: " + mode)


if __name__ == "__main__":
    anyio.run(main, Path(sys.argv[1]), sys.argv[2])
