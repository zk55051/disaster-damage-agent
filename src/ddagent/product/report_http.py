"""Session-bound, loopback-only case reports and byte-verified downloads."""

import base64
import functools
import json
import time
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

import anyio
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from ddagent.config import GatewayConfig
from ddagent.data.io import json_bytes, read_json
from ddagent.gateway.auth import tokens
from ddagent.gateway.evidence import authorized, signed_url
from ddagent.gateway.sessions import SessionStore
from ddagent.hashing import sha256_bytes
from ddagent.ledger import store as disk
from ddagent.product.accuracy import verified_accuracy
from ddagent.product.confidence import confidence_band, load_region_confidence
from ddagent.product.health import read_health
from ddagent.product.report import TEMPLATE_SHA, _bound_file, render
from ddagent.product.report_export import capture
from ddagent.product.review import Conflict, Inventory, snapshot
from ddagent.product.review_ui import PairingRequired, ReviewBrowser
from ddagent.product.upload import loopback_origin
from ddagent.schemas.session import Session

HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
}
MEDIA = {
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".geojson": "application/geo+json",
    ".json": "application/json",
    ".pdf": "application/pdf",
}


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
    if (
        session.state not in {"closed", "submitted"}
        or not any(s.verdict != "rejected" for s in store.submits[session.session])
        or any(disk.child(directory, n).exists() for n in ("answer_pending.json", "output_pending.json"))
    ):
        raise ValueError("未完成")
    return read_json(disk.child(directory, "evidence", "downloads.json"))


def _download(key: str, data: bytes, inline: bool = False) -> Response:
    media = MEDIA.get(Path(key).suffix, "application/octet-stream")
    disposition = "inline" if inline else "attachment"
    return Response(
        data,
        media_type=media,
        headers={
            **HEADERS,
            "X-Content-SHA256": sha256_bytes(data),
            "Content-Disposition": f'{disposition}; filename="{key}"',
        },
    )


def report_routes(
    config: GatewayConfig,
    lookup_store: Callable[[str], SessionStore | None],
    *,
    derived_root: Path | None = None,
) -> list[Route]:
    # Rendering an export makes a nested HTTP GET. Only writers and export jobs
    # share this lock, so the browser can read the same revision during capture.
    export_lock = anyio.Lock()
    browser = ReviewBrowser(tokens(config.auth)[1])

    async def serve(request: Request) -> Response:
        if not loopback_origin(request) or not authorized(config, request):
            return JSONResponse({"error": "需要有效的本机报告链接"}, status_code=403, headers=HEADERS)
        token = request.path_params["session"]
        store = lookup_store(token)
        session = store.get(token) if store else None
        if not store or not session or session.profile != "base" or session.group != "DEMO":
            return JSONResponse({"error": "案例不可用"}, status_code=404, headers=HEADERS)
        key = request.path_params.get("resource")
        if request.method == "POST" and key != "review":
            return Response(status_code=405, headers={**HEADERS, "Allow": "GET"})
        prefix = f"/reports/{token}/"
        exp = int(request.query_params["exp"])
        exporting = key in {"report.pdf", "screenshot.png"}
        writing = request.method == "POST"
        try:
            fields = await browser.form(request, session) if writing else None
            async with export_lock if exporting or writing else nullcontext():
                async with store.locks[token]:
                    files = await anyio.to_thread.run_sync(_files, store, session)
                    if key in files:
                        data = await anyio.to_thread.run_sync(_read, store, session, files, key)
                        return _download(key, data, key in {"pre_image.png", "post_image.png", "overlay.png"})
                    if key not in {
                        None,
                        "print",
                        "review",
                        "review-summary.json",
                        "report.pdf",
                        "screenshot.png",
                    }:
                        return Response(status_code=404, headers=HEADERS)

                    def prepare():
                        report = json.loads(_read(store, session, files, "receipt.json"))
                        if session.task_id != report["case_id"] + "_task0":
                            raise ValueError("case identity mismatch")
                        attempt = store.directory(session)
                        folder = (
                            disk.child(derived_root, sha256_bytes(token.encode()))
                            if derived_root
                            else disk.child(attempt, "region-review")
                        )
                        folder.mkdir(exist_ok=True)
                        accuracy = verified_accuracy(report)
                        case = getattr(store, "case", None)
                        if case and (case.case_id != report["case_id"] or case.weight_sha256 != report["weight_sha256"]
                                     or case.public_root != store.paths.data_public):
                            raise ValueError("report and case registration differ")
                        if case:
                            for role, name in (("pre_image", case.pre_rel), ("post_image", case.post_rel)):
                                _bound_file(case.public_root, str(case.public_root / "images" / name),
                                            report["inputs"][role])
                        health = read_health(case) if case else None
                        state = inventory = scores = None
                        latest, digest = {}, None
                        if report["complete"]:
                            ledger = disk.child(attempt, "ledger.json").read_bytes()
                            entries = {row["handle"]: row["sha256"] for row in json.loads(ledger)}
                            if any(
                                entries.get(handle) != item["sha256"]
                                for handle, item in report["files"].items()
                            ):
                                raise ValueError("report differs from source ledger")
                            inventory = Inventory.build(
                                report,
                                token,
                                sha256_bytes(ledger),
                                files["receipt.json"]["sha256"],
                                functools.partial(_read, store, session, files),
                            )
                            state, digest, latest = snapshot(folder, inventory)
                            if case:
                                scores = load_region_confidence(case, inventory)
                        identity = sha256_bytes(
                            json_bytes(
                                [
                                    TEMPLATE_SHA,
                                    files["receipt.json"]["sha256"],
                                    digest,
                                    accuracy["sha256"] if accuracy else None,
                                    health, scores,
                                ]
                            )
                        )
                        if request.query_params.getlist("v") not in ([], [identity]):
                            raise Conflict("report version changed")
                        urls = {k: signed_url(config, prefix + k, exp) for k in files}
                        for name in ("screenshot.png", "report.pdf", "review-summary.json"):
                            urls[name] = signed_url(config, prefix + name, exp) + "&v=" + identity
                        urls["review"] = signed_url(config, prefix + "review", exp)
                        if key == "review":
                            if not inventory:
                                raise ValueError("no complete region evidence")
                            if writing:
                                return browser.save(fields, folder, inventory, config, request, session)
                            return browser.page(
                                request, config, store, session, report, inventory, state, latest, scores
                            )
                        if key == "review-summary.json":
                            if digest is None:
                                raise ValueError("no review snapshot")
                            return _download(key, json_bytes(state))
                        if exporting:
                            return folder, identity
                        images = {role: urls[name] for role, name in report["pictures"].items()}
                        priorities = None
                        if scores is not None:
                            sources = {
                                entry.role: _bound_file(store.paths.data_public, entry.abs_path, entry.sha256)
                                for entry in store.inputs[token] if entry.role in ("pre_image", "post_image")
                                and entry.sha256 == report["inputs"][entry.role]
                            }
                            if set(sources) != {"pre_image", "post_image"}:
                                raise ValueError("missing paired report images")
                            priorities = []
                            for region in inventory.ordered("damaged", scores)[:5]:
                                region_key = region["key"]
                                score = scores[region_key]
                                priorities.append({
                                    **region, "score": score, "band": confidence_band(score),
                                    "pre": inventory.crop(region_key, sources["pre_image"]),
                                    "post": inventory.crop(region_key, sources["post_image"]),
                                })
                        html = render(
                            report,
                            urls,
                            images,
                            files["receipt.json"]["sha256"],
                            printing=key == "print",
                            review=state,
                            review_sha=digest,
                            accuracy=accuracy,
                            health=health, priorities=priorities,
                        )
                        return HTMLResponse(html, headers=HEADERS)

                    result = await anyio.to_thread.run_sync(prepare)
                    if isinstance(result, Response):
                        return result
                    folder, identity = result

                def export():
                    saved = disk.child(folder, f"{key}.{identity}.json")
                    if saved.exists():
                        item = read_json(saved)
                        data = base64.b64decode(item["data"], validate=True)
                        if sha256_bytes(data) != item["sha256"]:
                            raise ValueError("export bytes changed")
                        return data
                    port = config.server.port or request.scope["server"][1]
                    view = prefix + "print" if key == "report.pdf" else prefix.rstrip("/")
                    url = (
                        f"http://127.0.0.1:{port}"
                        + signed_url(config, view, min(exp, int(time.time()) + 60))
                        + "&v="
                        + identity
                    )
                    data = capture(
                        url,
                        key == "report.pdf",
                        secret_envs=(
                            config.auth.agent_token_env,
                            config.auth.admin_token_env,
                            config.auth.signing_secret_env,
                        ),
                    )
                    if not data.startswith(b"%PDF-" if key == "report.pdf" else b"\x89PNG\r\n\x1a\n"):
                        raise ValueError("incomplete browser export")
                    disk.write_json(
                        saved, {"sha256": sha256_bytes(data), "data": base64.b64encode(data).decode("ascii")}
                    )
                    return data

                return _download(key, await anyio.to_thread.run_sync(export))
        except PairingRequired:
            return JSONResponse({"error": "需要本机浏览器配对及同源提交"}, status_code=403, headers=HEADERS)
        except Conflict:
            return JSONResponse({"error": "报告版本已更新，请刷新页面。"}, status_code=409, headers=HEADERS)
        except (OSError, ValueError, KeyError, TypeError, TimeoutError):
            return JSONResponse(
                {"status": "未完成", "error": "报告或证据当前不可用"}, status_code=409, headers=HEADERS
            )

    return [
        Route("/reviews/pair/{pair}", browser.approve, methods=["POST"]),
        Route("/reports/{session}", serve),
        Route("/reports/{session}/{resource}", serve, methods=["GET", "POST"]),
    ]
