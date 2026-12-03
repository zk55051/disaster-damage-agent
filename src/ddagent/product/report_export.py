"""Open loopback reports in a temporary Chromium profile without putting capabilities in argv."""

import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psutil

from ddagent.ops.redact import SECRET_NAME


def _browser() -> str:
    for command in ("chromium", "chromium-browser", "google-chrome", "msedge"):
        path = shutil.which(command)
        if path:
            return path
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        for suffix in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            if os.environ.get(env):
                path = Path(os.environ[env]) / suffix
                if path.is_file():
                    return str(path)
    raise OSError("an installed Chromium browser is required for report exports")


def capture(url: str, pdf: bool, *, secret_envs: tuple[str, ...] = (), interactive: bool = False) -> bytes:
    """Navigate via CDP so the report capability never appears on the command line."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    address = urlsplit(url)
    if address.scheme != "http" or address.hostname != "127.0.0.1" or address.username or address.password:
        raise ValueError("only the loopback report is renderable")
    safe_env = {k: v for k, v in os.environ.items() if not SECRET_NAME.search(k) and k not in secret_envs
                and not k.lower().endswith("_proxy")}
    with tempfile.TemporaryDirectory(prefix="ddagent-report-") as temp:
        profile = Path(temp)
        command = [_browser(), "--incognito" if interactive else "--headless", "--disable-gpu", "--disable-background-networking", "--disable-sync",
                   "--disable-extensions", "--disable-component-update", "--no-first-run", "--no-proxy-server",
                   "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--remote-debugging-address=127.0.0.1",
                   "--remote-debugging-port=0", f"--user-data-dir={profile}", "about:blank"]
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=safe_env,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 45
            port_file = profile / "DevToolsActivePort"
            while not port_file.exists():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise OSError("local browser did not start")
                time.sleep(.05)
            port = int(port_file.read_text(encoding="ascii").splitlines()[0])
            with httpx.Client(trust_env=False, timeout=5) as client:
                response = client.get(f"http://127.0.0.1:{port}/json/list")
                response.raise_for_status()
            page = next(row for row in response.json() if row["type"] == "page" and row["url"] == "about:blank")
            endpoint = urlsplit(page["webSocketDebuggerUrl"])
            if endpoint.scheme != "ws" or endpoint.hostname != "127.0.0.1" or endpoint.port != port:
                raise OSError("unexpected browser control endpoint")
            with connect(endpoint.geturl(), proxy=None, max_size=48 << 20, open_timeout=6, close_timeout=1) as ws:
                sequence = 0

                def invoke(method: str, **params) -> dict:
                    nonlocal sequence
                    sequence += 1
                    ws.send(json.dumps({"id": sequence, "method": method, "params": params}))
                    while time.monotonic() < deadline:
                        message = json.loads(ws.recv(timeout=max(.05, deadline - time.monotonic())))
                        if message.get("id") == sequence:
                            if "error" in message:
                                raise OSError("browser could not render report")
                            return message["result"]
                    raise TimeoutError("report capture timed out")

                invoke("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
                if invoke("Page.navigate", url=url).get("errorText"):
                    raise OSError("loopback navigation failed")
                marker = ("main[data-workbench]" if interactive and address.path == "/workbench"
                          else "main[data-case-report]")
                while time.monotonic() < deadline:
                    result = invoke("Runtime.evaluate", expression=(
                        f"document.readyState === 'complete' && !!document.querySelector('{marker}') && "
                        "[...document.images].every(i => i.complete && i.naturalWidth > 0)"))
                    if result["result"].get("value") is True:
                        break
                    time.sleep(.08)
                else:
                    raise TimeoutError("report images were not ready")
                if interactive:
                    # The report stays usable until the operator closes this private window.
                    process.wait()
                    return b""
                if pdf:
                    captured = invoke("Page.printToPDF", printBackground=True, displayHeaderFooter=False,
                                      preferCSSPageSize=True)["data"]
                else:
                    bounds = invoke("Page.getLayoutMetrics")["cssContentSize"]
                    clip = {"x": 0, "y": 0, "width": bounds["width"], "height": bounds["height"], "scale": 1}
                    captured = invoke("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                                      clip=clip)["data"]
                return base64.b64decode(captured, validate=True)
        except (WebSocketException, StopIteration, httpx.HTTPError) as exc:
            raise OSError("local browser could not complete report export") from exc
        finally:
            if process.poll() is None:
                try:
                    children = psutil.Process(process.pid).children(recursive=True)
                except psutil.NoSuchProcess:
                    children = []
                for child in reversed(children):
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                _, alive = psutil.wait_procs(children, timeout=2)
                for child in alive:
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                psutil.wait_procs(alive, timeout=2)
