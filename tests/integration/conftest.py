"""Real SDK HTTP fixture: a clean gateway process on a reserved random loopback port."""

import importlib.util
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import psutil
import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
HELPER = REPO / "tests/helpers/gateway_synthetic.py"
spec = importlib.util.spec_from_file_location("gateway_synthetic_helper", HELPER)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


@pytest.fixture
def gateway_setup(tmp_path):
    return helper.setup(tmp_path / "gateway", 0)


@pytest.fixture
def gateway_process(tmp_path, request):
    # Pass the already-bound socket to uvicorn in the child? The actual CLI owns
    # binding, so reserve a port immediately before spawning and wait for health.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = tmp_path / "gateway"
    config = helper.setup(root, port, checkpoint=getattr(request, "param", {}).get("checkpoint", False))
    if hasattr(request, "param"):
        raw = yaml.safe_load(config.read_text(encoding="utf-8"))
        if "deadline" in request.param:
            raw["budgets"]["session_deadline_s"] = request.param["deadline"]
        config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    env = {**os.environ, "DDA_AGENT_TOKEN": secrets.token_urlsafe(48),
           "DDA_ADMIN_TOKEN": secrets.token_urlsafe(48), "DDA_SIGNING_SECRET": secrets.token_urlsafe(48),
           "PYTHONDONTWRITEBYTECODE": "1"}
    log = root / "server.log"
    with log.open("w", encoding="utf-8") as stream:
        process = subprocess.Popen([sys.executable, "-B", "-m", "ddagent", "gateway", "serve",
                                    "--config", str(config), "--bridge", "fake"],
                                   cwd=REPO, env=env, stdout=stream, stderr=subprocess.STDOUT)
        url = f"http://127.0.0.1:{port}"
        try:
            for _ in range(300):
                if process.poll() is not None:
                    pytest.fail(log.read_text(encoding="utf-8"))
                try:
                    health = httpx.get(url + "/healthz", timeout=.3, trust_env=False)
                    if health.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.05)
            else:
                pytest.fail("gateway failed to become healthy")
            yield SimpleNamespace(url=url, root=root, config=config, process=process, env=env,
                                  agent={"Authorization": "Bearer " + env["DDA_AGENT_TOKEN"]},
                                  admin={"Authorization": "Bearer " + env["DDA_ADMIN_TOKEN"]})
        finally:
            children = psutil.Process(process.pid).children(recursive=True) if process.poll() is None else []
            # SIGTERM on Windows does not enter Python lifespan; lifecycle helper
            # separately tests graceful and partial startup shutdown in process.
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            assert all(not child.is_running() for child in children)
    text = log.read_text(encoding="utf-8")
    assert all(env[name] not in text for name in ("DDA_AGENT_TOKEN", "DDA_ADMIN_TOKEN", "DDA_SIGNING_SECRET"))
