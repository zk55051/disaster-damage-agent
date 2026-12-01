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
async def answer_gateway(gateway_case, monkeypatch):
    from ddagent.gateway.sessions import NewSession
    c = gateway_case
    for name, value in (("DDA_AGENT_TOKEN", "a"), ("DDA_ADMIN_TOKEN", "b"), ("DDA_SIGNING_SECRET", "c")):
        monkeypatch.setenv(name, value * 48)
    async def create(group="G3", task=0, run="answers"):
        return (await c.store.create(NewSession(run_id=run, task_id=f"synthetic_{task}_task0", group=group)))[0]
    async def call(session, alias, **args):
        return await c.executor.handle_call(alias, {"session": session.session, **args})
    async def chain(session):
        seg = await call(session, "seg_building_damage", pre_image_path="@in.pre_image.image_path",
                         post_image_path="@in.post_image.image_path")
        assert seg["status"] == "ok", seg
        area = await call(session, "ras_area", mask_path=seg["result"]["mask_path"], pixel_size_m=.3, classes=[3])
        assert area["status"] == "ok", area
        return area["result"]["area_m2"], f"@s{area['step']}.area_m2"
    c.create, c.call, c.chain = create, call, chain
    await c.bridge.start()
    try:
        yield c
    finally:
        await c.bridge.stop()


@pytest.fixture
def gateway_process(tmp_path, request):
    # Pass the already-bound socket to uvicorn in the child? The actual CLI owns
    # binding, so reserve a port immediately before spawning and wait for health.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = tmp_path / "gateway"
    config = helper.setup(root, port, checkpoint=getattr(request, "param", {}).get("checkpoint", False))
    if getattr(request, "param", {}).get("isolation_server"):
        isolation_path = REPO / "tests/helpers/isolation_server.py"
        isolation_spec = importlib.util.spec_from_file_location("isolation_server_helper", isolation_path)
        isolation_helper = importlib.util.module_from_spec(isolation_spec)
        isolation_spec.loader.exec_module(isolation_helper)
        isolation_helper.variants(root)
    if hasattr(request, "param"):
        raw = yaml.safe_load(config.read_text(encoding="utf-8"))
        if "deadline" in request.param:
            raw["budgets"]["session_deadline_s"] = request.param["deadline"]
        if request.param.get("demo"):
            raw["demo"].update(enabled=True, task_ids=["synthetic_0_task0"])
        if request.param.get("product"):
            raw["product"] = {"registry_root": str(root / "cases"), "runtime_root": str(root / "product_runs")}
            raw["group_profiles"]["DEMO"] = "base"
            raw["demo"].update(enabled=True, task_ids=[])
        if "mcp" in request.param:
            raw.setdefault("mcp", {}).update(request.param["mcp"])
        config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    env = {**os.environ, "DDA_AGENT_TOKEN": secrets.token_urlsafe(48),
           "DDA_ADMIN_TOKEN": secrets.token_urlsafe(48), "DDA_SIGNING_SECRET": secrets.token_urlsafe(48),
           "PYTHONDONTWRITEBYTECODE": "1"}
    log = root / "server.log"
    with log.open("w", encoding="utf-8") as stream:
        command = ([sys.executable, "-B", str(REPO / "tests/helpers/isolation_server.py"), str(config)]
                   if getattr(request, "param", {}).get("isolation_server") else
                   [sys.executable, "-B", "-m", "ddagent", "gateway", "serve",
                    "--config", str(config), "--bridge", "fake"])
        process = subprocess.Popen(command,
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


@pytest.fixture
async def isolation_client(gateway_process):
    """Real SDK calls paired with immediately durable, schema-validated audit."""
    import json

    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from ddagent.schemas.calls import Observation, ToolCallRecord

    gateway = gateway_process
    scopes, texts = {}, {}
    async with httpx.AsyncClient(base_url=gateway.url, headers=gateway.admin, trust_env=False,
                                 timeout=30) as admin:
        async with httpx.AsyncClient(headers=gateway.agent, trust_env=False, timeout=30) as http:
            async with streamable_http_client(gateway.url + "/mcp", http_client=http) as (rx, tx, get_id):
                async with ClientSession(rx, tx) as client:
                    await client.initialize()

                    async def create(run, task=0, group="G2"):
                        response = await admin.post("/admin/sessions", json={"run_id": run,
                            "task_id": f"synthetic_{task}_task0", "group": group})
                        assert response.status_code == 201, response.text
                        info = response.json()
                        scopes[info["session"]] = (gateway.root / "runs_root" / run /
                            f"synthetic_{task}_task0" / info["attempt_id"])
                        texts[info["session"]] = []
                        return info["session"]

                    def calls(token):
                        path = scopes[token] / "calls.jsonl"
                        return [ToolCallRecord.model_validate_json(row).model_dump(mode="json")
                                for row in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

                    async def call(token, alias, **args):
                        response = await client.call_tool(alias, {"session": token, **args})
                        assert response.isError is False and len(response.content) == 1
                        text = response.content[0].text
                        texts[token].append(text)
                        observation = json.loads(text)
                        Observation.model_validate(observation)
                        recorded = calls(token)[-1]
                        assert recorded["observation"] == observation
                        assert recorded["scope"]["session"] == token
                        assert str(gateway.root) not in text
                        return observation

                    yield SimpleNamespace(gateway=gateway, admin=admin, client=client, transport_id=get_id,
                        create=create, call=call, calls=calls, scopes=scopes, texts=texts)
