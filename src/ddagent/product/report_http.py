"""Session-bound, loopback-only case reports and byte-verified downloads."""

import base64
import functools
import time
from collections.abc import Callable
from pathlib import Path

import anyio
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from ddagent.config import GatewayConfig
from ddagent.data.io import read_json
from ddagent.gateway.evidence import authorized, signed_url
from ddagent.gateway.sessions import SessionStore
from ddagent.hashing import sha256_bytes
from ddagent.ledger import store as disk
from ddagent.product.report import TEMPLATE_SHA, render
from ddagent.product.report_export import capture
from ddagent.product.upload import loopback_origin
from ddagent.schemas.session import Session

HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
           "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
                                      "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"}
MEDIA = {".png": "image/png", ".tif": "image/tiff", ".tiff": "image/tiff", ".geojson": "application/geo+json",
         ".json": "application/json", ".pdf": "application/pdf"}


def _read(store: SessionStore, session: Session, files: dict, key: str) -> bytes:
    item = files[key]
    attempt = store.directory(session)
    if "artifact" in item:
        artifact = store.artifacts[session.session][item["artifact"]]
        if artifact.sha256 != item["sha256"]:
            raise ValueError("artifact identity changed")
        path = disk.child(attempt, *Path(artifact.path).relative_to(attempt).parts)
    else:
        path = disk.child(attempt, "evidence", item["filename"])
    data = path.read_bytes()
    if sha256_bytes(data) != item["sha256"]:
        raise ValueError("report download no longer matches its receipt")
    return data


def _files(store: SessionStore, session: Session) -> dict:
    directory = store.directory(session)
    if (session.state not in {"closed", "submitted"} or not any(s.verdict != "rejected"
            for s in store.submits[session.session]) or any(disk.child(directory, n).exists()
            for n in ("answer_pending.json", "output_pending.json"))):
        raise ValueError("未完成")
    return read_json(disk.child(directory, "evidence", "downloads.json"))


def _download(key: str, data: bytes, inline: bool = False) -> Response:
    media = MEDIA.get(Path(key).suffix, "application/octet-stream")
    disposition = "inline" if inline else "attachment"
    return Response(data, media_type=media, headers={**HEADERS, "X-Content-SHA256": sha256_bytes(data),
                    "Content-Disposition": f'{disposition}; filename="{key}"'})


def report_routes(config: GatewayConfig, lookup_store: Callable[[str], SessionStore | None]) -> list[Route]:
    # Browsers require the gateway to serve the print page while an export request is pending.
    export_lock = anyio.Lock()

    async def serve(request: Request) -> Response:
        if not loopback_origin(request):
            return JSONResponse({"error": "仅限本机"}, status_code=403)
        if not authorized(config, request):
            return JSONResponse({"error": "签名无效或已过期"}, status_code=403)
        token = request.path_params["session"]
        store = lookup_store(token)
        session = store.get(token) if store else None
        if not store or not session or session.profile != "base" or session.group != "DEMO":
            return JSONResponse({"error": "案例不可用"}, status_code=404)
        key = request.path_params.get("resource")
        prefix = f"/reports/{token}/"
        exp = int(request.query_params["exp"])
        try:
            async with store.locks[token]:
                files = await anyio.to_thread.run_sync(_files, store, session)
                if key in {None, "print"}:
                    def page():
                        import json
                        report = json.loads(_read(store, session, files, "receipt.json"))
                        urls = {k: signed_url(config, prefix + k, exp)
                                for k in [*files, "report.pdf", "screenshot.png"]}
                        images = {role: urls[name] for role, name in report["pictures"].items()}
                        return render(report, urls, images, files["receipt.json"]["sha256"], printing=key == "print")
                    return HTMLResponse(await anyio.to_thread.run_sync(page), headers=HEADERS)
                if key not in {"report.pdf", "screenshot.png"}:
                    data = await anyio.to_thread.run_sync(_read, store, session, files, key)
                    return _download(key, data, key in {"pre_image.png", "post_image.png", "overlay.png"})
            async with export_lock:
                directory = disk.child(store.directory(session), "evidence")
                saved = disk.child(directory, f"{key}.{TEMPLATE_SHA}.json")
                def export() -> bytes:
                    if saved.exists():
                        item = read_json(saved)
                        data = base64.b64decode(item["data"], validate=True)
                        if sha256_bytes(data) != item["sha256"]:
                            raise ValueError("export no longer matches its receipt")
                        return data
                    # This address comes from the configured bound listener, never a caller-controlled Host.
                    preferred_port = config.server.port
                    port = preferred_port or request.scope["server"][1]
                    view = prefix + "print" if key == "report.pdf" else prefix.rstrip("/")
                    url = f"http://127.0.0.1:{port}" + signed_url(config, view, min(exp, int(time.time()) + 60))
                    data = capture(url, key == "report.pdf", secret_envs=(config.auth.agent_token_env,
                        config.auth.admin_token_env, config.auth.signing_secret_env))
                    if not data.startswith(b"%PDF-" if key == "report.pdf" else b"\x89PNG\r\n\x1a\n"):
                        raise ValueError("incomplete browser export")
                    disk.write_json(saved, {"sha256": sha256_bytes(data), "data": base64.b64encode(data).decode("ascii")})
                    return data
                return _download(key, await anyio.to_thread.run_sync(functools.partial(export)))
        except (OSError, ValueError, KeyError, TypeError, TimeoutError):
            return JSONResponse({"status": "未完成", "error": "报告或证据当前不可用"}, status_code=409, headers=HEADERS)

    return [Route("/reports/{session}", serve), Route("/reports/{session}/{resource}", serve)]
