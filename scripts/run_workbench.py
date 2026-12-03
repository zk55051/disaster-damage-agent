"""Launch the local workbench. Pass --help for unattended and operator modes."""

import argparse
import contextlib
import json
import os
import re
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_RUNTIME = Path("D:/dda/runtime/n18") if os.name == "nt" else Path.home() / ".local/state/ddagent"
DEFAULT_REGISTRY = Path("D:/dda/my_cases") if os.name == "nt" else Path.home() / ".local/share/ddagent/cases"


def save(path, fields):
    spool = path.with_suffix("." + uuid.uuid4().hex)
    spool.write_text(json.dumps(fields, ensure_ascii=False) + "\n", encoding="utf8", newline="\n")
    os.replace(spool, path)


@contextlib.contextmanager
def owner_lock(control):
    with (control / "owner.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def safe_root(path):
    path = path.expanduser().resolve()
    if any(part.casefold().startswith("onedrive") for part in path.parts):
        raise ValueError("运行目录或案例库位于 OneDrive，请指定非同步本地磁盘。")
    if os.name == "nt" and not path.is_relative_to(Path("D:/dda")):
        raise ValueError("工作台运行目录及案例库须在 D:\\dda 下。")
    return path


def request(control, action, pair):
    state = json.loads((control / "owner.json").read_bytes())
    identity = state["owner_id"]
    if not re.fullmatch("[0-9a-f]{32}", identity) or state["phase"] == "closed":
        raise ValueError("工作台 owner 已退出。")
    if pair is not None and not re.fullmatch("[0-9a-f]{16}", pair):
        raise ValueError("请提供网页显示的 16 位公开配对号。")
    save(control / f"{identity}-{action}.json", {"pair": pair} if pair else {})


def prompt_key(record, stop_path, allow_offline):
    import tkinter as tk
    from tkinter import ttk

    win = tk.Tk()
    win.title("黔哨灾损智核 · 华为云 MaaS 凭据")
    panel = ttk.Frame(win, padding=22)
    panel.grid(sticky="nsew")
    ttk.Label(panel, text="西南-贵阳一 · 华为云 MaaS API Key").grid(sticky="w")
    ttk.Label(panel, text="仅保存在本次工作台的进程内存中。输入本身不会调用模型。").grid(sticky="w", pady=(5, 12))
    entry = ttk.Entry(panel, show="*", width=52, exportselection=False)
    entry.grid(sticky="ew")
    result = []

    def accept():
        key = entry.get().strip()
        if not key or len(key) > 4096 or not key.isascii() or not key.isprintable():
            win.bell()
            return
        entry.delete(0, "end")
        result.append(key)
        win.destroy()

    def offline():
        result.append("")
        win.destroy()

    buttons = ttk.Frame(panel)
    buttons.grid(sticky="e", pady=(14, 0))
    if allow_offline:
        ttk.Button(buttons, text="仅进入本机工作台", command=offline).pack(side="left", padx=5)
    ttk.Button(buttons, text="保存在本次会话", command=accept).pack(side="left")
    win.bind("<Return>", lambda _: accept())
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.resizable(False, False)
    win.update_idletasks()
    win.lift()
    win.attributes("-topmost", True)
    win.after(900, lambda: win.attributes("-topmost", False))
    entry.focus_force()

    def visible():
        if win.winfo_viewable():
            record("waiting_key", input_visible=True)
        else:
            win.after(100, visible)

    def stop_if_requested():
        if stop_path.exists():
            win.destroy()
        else:
            win.after(300, stop_if_requested)

    win.after(100, visible)
    win.after(300, stop_if_requested)
    win.mainloop()
    return result[0] if result else None


def run(args):
    runtime, registry = safe_root(args.runtime), safe_root(args.registry)
    control = runtime / "owner"
    control.mkdir(parents=True, exist_ok=True)
    for option, action in (("resume_owner", "start"), ("reload_owner", "reload"), ("request_preflight", "preflight"),
                           ("authorize_pair", "pair"), ("stop_owner", "stop")):
        if getattr(args, option):
            request(control, action, args.authorize_pair if option == "authorize_pair" else None)
            return 0
    with owner_lock(control):
        identity = uuid.uuid4().hex
        def signal(action):
            return control / f"{identity}-{action}.json"

        def record(phase, **extra):
            save(control / "owner.json", {"owner_id": identity, "pid": os.getpid(), "phase": phase,
                 "port": args.port, "utc": datetime.now(UTC).isoformat(), **extra})

        gateway = browser = probe = None
        key = os.environ.pop("DDA_MAAS_API_KEY", "") if not args.offline else ""
        try:
            if not key and not args.offline:
                key = prompt_key(record, signal("stop"), not args.credential_window)
                if key is None:
                    return 0
            while gateway is None:
                if args.credential_window:
                    record("key_held", key_present=bool(key))
                    while not signal("start").is_file():
                        if signal("stop").exists():
                            return 0
                        time.sleep(.25)
                    signal("start").unlink()
                from ddagent.product import workbench_launch as launch
                env = launch.gateway_environment(runtime, key)
                record("starting", key_present=bool(key))
                try:
                    gateway = launch.start_gateway(REPO, runtime, registry, args.port, env)
                except (OSError, RuntimeError, ValueError) as exc:
                    if not args.credential_window:
                        raise
                    save(control / "launch_error.json", {"type": type(exc).__name__, "port": args.port})
            origin = f"http://127.0.0.1:{args.port}"
            if not args.no_browser:
                browser = launch.open_browser(origin, env["DDA_WORKBENCH_TICKET"], runtime)
            record("ready", key_present=bool(key), browser_started=browser is not None)
            if sys.stdout is not None:
                print(f"本机工作台 {origin}/workbench；关闭启动器或按 Ctrl+C 结束。", flush=True)
            preflight_requested = False
            while gateway.poll() is None and not signal("stop").exists():
                if signal("pair").exists():
                    pair = json.loads(signal("pair").read_bytes())["pair"]
                    signal("pair").unlink()
                    launch.approve_pair(origin, env["DDA_ADMIN_TOKEN"], pair)
                if signal("preflight").exists() and not preflight_requested:
                    preflight_requested = True
                    probe = launch.start_probe(origin, env, runtime, registry)
                if probe is not None and probe.poll() is not None:
                    record("ready", key_present=bool(key), preflight_exit=probe.returncode)
                    signal("preflight").unlink(missing_ok=True)
                    probe = None
                if browser is not None and browser.poll() is not None:
                    break
                time.sleep(.3)
            return 0 if gateway.poll() in {None, 0} else 1
        finally:
            if gateway is not None:
                for process in (probe, browser, gateway):
                    if process is not None:
                        launch.stop_child(process)
            key = None
            record("closed")


def main(argv=None):
    parser = argparse.ArgumentParser(description="本机传图、对话和复核工作台")
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--port", type=int, default=8080)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--credential-window", action="store_true", help="受保护星号框，仅持有凭据并等待启动信号")
    modes.add_argument("--resume-owner", action="store_true", help="让已输入凭据的 owner 启动本机网关")
    modes.add_argument("--reload-owner", action="store_true", help="保留 owner 和凭据，只重启其本机网关")
    modes.add_argument("--request-preflight", action="store_true", help="对当前网关提交一次 Santa Rosa 预检")
    modes.add_argument("--authorize-pair", metavar="PAIR", help="让当前 owner 授权本机浏览器的公开配对号")
    modes.add_argument("--stop-owner", action="store_true", help="关闭本运行目录对应的 owner 和所持子进程")
    modes.add_argument("--offline", action="store_true", help="跳过凭据窗口，仅使用本机功能")
    parser.add_argument("--no-browser", action="store_true", help="启动网关，供自动化浏览器自行访问")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("无效端口")
    try:
        return run(args)
    except (OSError, RuntimeError, ValueError) as exc:
        if sys.stderr is not None:
            message = "检测到 OneDrive 同步目录，请改用本地 D:\\dda。" if "OneDrive" in str(exc) else type(exc).__name__
            print("本机工作台启动或控制未完成：" + message, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
