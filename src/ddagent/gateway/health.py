"""Read-only readiness; unavailable measurements remain unavailable."""

import re
import shutil

from ddagent.ledger import store as disk

MIN_FREE_BYTES = 20_000_000_000  # 20 GB (decimal), inclusive boundary.


def snapshot(config, paths, store, cache, bridge, *, disk_usage=shutil.disk_usage) -> dict:
    try:
        alive = bridge.alive()
        states = bridge.service_states() if hasattr(bridge, "service_states") else {}
    except Exception:
        alive, states = {}, {}
    services = {}
    for name in config.bridge.servers:
        value = alive.get(name)
        state = states.get(name, "alive" if value is True else "dead" if value is False else "unknown")
        services[name] = {"alive": value if type(value) is bool else None, "state": state}
    disks = {}
    for name in ("runs_root", "cache_root"):
        try:
            root = getattr(paths, name)
            if not root.is_dir():
                raise OSError("missing storage directory")
            # statvfs/disk_usage can succeed even when the directory is unreadable.
            with __import__("os").scandir(root) as entries:
                next(entries, None)
            free = disk_usage(root).free
            if type(free) is not int or free < 0:
                raise ValueError("unknown free space")
            disks[name] = {"free_bytes": free, "minimum_bytes": MIN_FREE_BYTES, "ok": free >= MIN_FREE_BYTES}
        except Exception:
            disks[name] = {"free_bytes": None, "minimum_bytes": MIN_FREE_BYTES, "ok": False}
    try:
        count = 0
        for entry in sorted(cache.root.iterdir()):
            disk.child(cache.root, entry.name)
            if entry.name == "_quarantine":
                continue
            if not re.fullmatch(r"[0-9a-f]{64}", entry.name):
                raise ValueError("unknown cache entry")
            if entry.name in cache.uncommitted:
                continue
            cache._receipt(entry.name)
            count += 1
        cache_status = {"entries": count, "ok": True}
    except Exception:
        cache_status = {"entries": None, "ok": False}
    try:
        open_count = sum(s.state == "open" for s in store.sessions.values())
    except Exception:
        open_count = None
    return {"ok": bool(services) and all(s["alive"] is True for s in services.values())
            and all(d["ok"] for d in disks.values()) and cache_status["ok"] and open_count is not None,
            "bridge": {"mode": config.bridge.mode, "services": services,
                       "servers_alive": {name: s["alive"] for name, s in services.items()}},
            "cache": cache_status, "open_sessions": open_count, "disks": disks}
