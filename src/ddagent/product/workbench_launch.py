"""Local workbench process, configuration and operator-only launch plumbing."""

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import psutil
import yaml

from ddagent.data.io import json_bytes
from ddagent.gateway.schema_profiles import WORKFLOW_TOOLS
from ddagent.ledger.store import write_bytes
from ddagent.ops.redact import SECRET_NAME

_owner_job = None


def _protect_owner():
    """Windows reaps the complete private process tree even if its owner is terminated."""
    global _owner_job
    if os.name != "nt" or _owner_job is not None:
        return
    import win32api
    import win32job

    job = win32job.CreateJobObject(None, "Local\\DDA-workbench-" + uuid.uuid4().hex)
    limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    _owner_job = job


def _clean_environment():
    return {k: v for k, v in os.environ.items()
            if not SECRET_NAME.search(k) and k != "DDA_WORKBENCH_TICKET" and not k.lower().endswith("_proxy")}


def gateway_environment(runtime: Path, key: str) -> dict[str, str]:
    tmp = runtime / "temp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = _clean_environment()
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp),
               NO_PROXY="127.0.0.1,localhost", NO_ALBUMENTATIONS_UPDATE="1",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TORCH_HOME=str(runtime / "torch-cache"),
               HF_HOME=str(runtime / "hf-cache"), MPLCONFIGDIR=str(runtime / "matplotlib"),
               DDA_WORKBENCH_TICKET=secrets.token_urlsafe(32))
    for name in ("DDA_AGENT_TOKEN", "DDA_ADMIN_TOKEN", "DDA_SIGNING_SECRET"):
        env[name] = secrets.token_urlsafe(40)
    if key:
        env["DDA_MAAS_API_KEY"] = key
    return env


def make_config(repo: Path, runtime: Path, registry: Path, port: int) -> Path:
    """Build a private deployment from the product example and its fixed five-tool view."""
    prep = repo.parent / "prep"
    template = repo / "configs/gateway.product.example.yaml"
    gateway = yaml.safe_load(template.read_text("utf8"))
    resources = Path(os.environ.get("DDA_WORKBENCH_RESOURCES", prep / "N08/C/seed-public")).resolve()
    contracts = Path(os.environ.get("DDA_WORKBENCH_CONTRACTS",
                                     prep / "N06/dev_v2/contracts/tool_contracts.scalar19.v2.json")).resolve()
    if not contracts.is_file() or not (resources / ".ddagent_public_root.json").is_file():
        raise ValueError("找不到固定契约或已登记权重来源")
    config_dir = runtime / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    paths = {key: str(runtime / "storage" / key) for key in
             ("public_tasks", "runs_root", "bridge_tmp", "cache_root", "artifacts", "eval_root")}
    paths.update(data_public=str(resources), data_full=str(runtime / "deny" / "full"),
                 gold_root=str(runtime / "deny" / "gold"), event_split=str(repo / "configs/event_split.json"),
                 preregistration=str(repo / "configs/preregistration.json"))
    paths_file = config_dir / "paths.yaml"
    gateway.update(paths_config=str(paths_file), contracts=str(contracts), whitelist=str(repo / "configs/tool_whitelist.json"))
    gateway["server"].update(host="127.0.0.1", port=port, public_base_url=f"http://127.0.0.1:{port}")
    gateway["product"].update(registry_root=str(registry), runtime_root=str(runtime / "cases"))
    gateway["logging"].update(dir=str(runtime / "logs"))
    gateway["mcp"]["expose_tools"] = [name for name in gateway["mcp"]["expose_tools"] if name in WORKFLOW_TOOLS]
    if set(gateway["mcp"]["expose_tools"]) != WORKFLOW_TOOLS:
        raise ValueError("固定工作流工具集合不完整")
    write_bytes(paths_file, json_bytes(paths))
    gateway_file = config_dir / "gateway.yaml"
    write_bytes(gateway_file, json_bytes(gateway))
    return gateway_file


def _child(args, env, *, cwd=None, stdin=subprocess.DEVNULL):
    python = Path(sys.executable)
    if python.stem.lower() == "pythonw":
        python = python.with_name("python.exe")
    return subprocess.Popen([str(python), "-B", "-X", "utf8", *args], env=env, cwd=cwd,
                            stdin=stdin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def stop_child(child):
    if isinstance(child, _ReloadableGateway):
        child.close()
        return
    if child.poll() is not None:
        return
    try:
        root = psutil.Process(child.pid)
        owned = root.children(recursive=True) + [root]
        for process in reversed(owned):
            try:
                process.terminate()
            except psutil.NoSuchProcess:
                pass
        _, live = psutil.wait_procs(owned, timeout=4)
        for process in live:
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
        child.wait(timeout=5)
    except psutil.NoSuchProcess:
        pass


class _ReloadableGateway:
    """Keep a paid-session owner alive while it reloads only its own gateway after code updates."""

    def __init__(self, child, start, runtime):
        self.child = child
        self.start = start
        control = runtime / "owner"
        owner = json.loads((control / "owner.json").read_bytes())
        self.reload = control / (owner["owner_id"] + "-reload.json")
        self.receipt = control / "gateway_reload.json"
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.worker = threading.Thread(target=self._watch, daemon=True)
        self.worker.start()

    def _watch(self):
        while not self.closed.wait(.3):
            if not self.reload.is_file():
                continue
            with self.lock:
                self.reload.unlink(missing_ok=True)
                stop_child(self.child)
                try:
                    self.child = self.start()
                except (OSError, RuntimeError) as exc:
                    write_bytes(self.receipt, json_bytes({"ready": False, "error_class": type(exc).__name__}))
                else:
                    write_bytes(self.receipt, json_bytes({"ready": True, "gateway_pid": self.child.pid}))

    def poll(self):
        with self.lock:
            return self.child.poll()

    def close(self):
        self.closed.set()
        with self.lock:
            stop_child(self.child)


def start_gateway(repo, runtime, registry, port, env):
    with socket.socket() as check:
        check.bind(("127.0.0.1", port))
    _protect_owner()
    config = make_config(repo, runtime, registry, port)
    def spawn():
        return _ready_gateway(repo, config, port, env)
    child = spawn()
    if (runtime / "owner/owner.json").is_file():
        return _ReloadableGateway(child, spawn, runtime)
    return child


def _ready_gateway(repo, config, port, env):
    child = _child(["-m", "ddagent", "gateway", "serve", "--config", str(config), "--bridge", "stdio"], env, cwd=repo)
    try:
        deadline = time.monotonic() + 90
        owner = psutil.Process(child.pid)
        with httpx.Client(trust_env=False, timeout=2) as client:
            while time.monotonic() < deadline and child.poll() is None:
                if any(c.status == psutil.CONN_LISTEN and c.laddr == ("127.0.0.1", port)
                       for c in owner.net_connections(kind="tcp")):
                    health = client.get(f"http://127.0.0.1:{port}/healthz")
                    if health.status_code == 200 and health.json().get("ok"):
                        return child
                time.sleep(.4)
        raise RuntimeError("网关未就绪")
    except BaseException:
        stop_child(child)
        raise


def open_browser(origin, ticket, runtime):
    env = _clean_environment()
    env.update(TEMP=str(runtime / "temp"), TMP=str(runtime / "temp"), TMPDIR=str(runtime / "temp"))
    child = _child(["-m", __name__, "browser"], env, stdin=subprocess.PIPE)
    try:
        child.stdin.write(json_bytes({"origin": origin, "ticket": ticket}))
    finally:
        child.stdin.close()
    return child


def approve_pair(origin, admin, pair):
    if not re.fullmatch("[a-f0-9]{16}", pair):
        raise ValueError("配对号格式无效")
    with httpx.Client(trust_env=False, timeout=5) as client:
        response = client.post(origin + "/workbench/pair/" + pair, headers={"Authorization": "Bearer " + admin})
    return response.status_code == 200


def start_probe(origin, env, runtime, registry):
    if not env.get("DDA_MAAS_API_KEY"):
        raise ValueError("贵阳一 MaaS 凭据尚未输入")
    safe_env = _clean_environment()
    safe_env.update(DDA_ADMIN_TOKEN=env["DDA_ADMIN_TOKEN"], TEMP=str(runtime / "temp"), TMP=str(runtime / "temp"))
    return _child(["-m", __name__, "preflight", origin, str(runtime)], safe_env)


def preflight(origin: str, runtime: Path) -> int:
    """Dispatch one real Santa Rosa question using the workbench's authenticated product route."""
    from ddagent.product.workbench_probe import attempts, call_summary, safe_error, usage, verify_report

    folder = runtime / "owner"
    proof = {"case": "Santa Rosa", "submitted": False, "report_verified_by_gateway": False}
    record = folder / "preflight.json"
    if (folder / "preflight.claim").exists():
        return 1
    start_id = usage(runtime)["last_id"]
    before = set()
    case_id = None
    try:
        with httpx.Client(base_url=origin, trust_env=False, timeout=800,
                          headers={"Origin": origin}, follow_redirects=False) as client:
            pairing = client.post("/workbench/pair", json={})
            pairing.raise_for_status()
            if not approve_pair(origin, os.environ["DDA_ADMIN_TOKEN"], pairing.json()["pair"]):
                raise ValueError("回环审批未通过")
            cases = client.get("/workbench/cases")
            cases.raise_for_status()
            selected = [r for r in cases.json()["cases"] if "santa rosa" in r["name"].casefold()]
            if len(selected) != 1:
                raise ValueError("Santa Rosa 案例未唯一确定")
            case_id = selected[0]["case_id"]
            before = attempts(runtime, case_id)
            # No external work occurred before this point. Claim immediately before dispatch.
            with (folder / "preflight.claim").open("x", encoding="utf8") as file:
                file.write("one Santa Rosa request\n")
            proof["submitted"] = True
            response = client.post("/workbench/chat", json={"case_id": selected[0]["case_id"],
                                   "question": "请出一份完整建筑灾损初筛报告，给出七项统计、步骤证据与优先复核建议。"})
            proof["http_status"] = response.status_code
            data = response.json()
            if data.get("model_error_code"):
                proof["model_error_code"] = safe_error(data["model_error_code"])
            response.raise_for_status()
            if not data.get("report_url"):
                proof["status"] = "no_accepted_report"
                return 1
            fresh = attempts(runtime, case_id) - before
            if len(fresh) != 1:
                raise ValueError("无法独立绑定预检会话")
            proof.update(verify_report(client, origin, data["report_url"], case_id, fresh.pop()))
            proof["report_verified_by_gateway"] = True
            return 0
    except (OSError, ValueError, KeyError, httpx.HTTPError) as exc:
        proof["error_class"] = type(exc).__name__
        return 1
    finally:
        if case_id and proof["submitted"]:
            fresh = attempts(runtime, case_id) - before
            if len(fresh) == 1:
                proof.update(call_summary(fresh.pop())[1])
        proof["budget"] = usage(runtime, start_id)
        if proof["submitted"] or not (folder / "preflight.claim").exists():
            write_bytes(record, json_bytes(proof))


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["browser"]:
            from ddagent.product.report_export import capture
            payload = json.loads(sys.stdin.buffer.read(4096))
            capture(payload["origin"] + "/workbench#launch=" + payload["ticket"], False, interactive=True)
        elif len(sys.argv) == 4 and sys.argv[1] == "preflight" and re.fullmatch(r"http://127\.0\.0\.1:\d+", sys.argv[2]):
            raise SystemExit(preflight(sys.argv[2], Path(sys.argv[3])))
        else:
            raise SystemExit(1)
    except Exception:
        raise SystemExit(1) from None
