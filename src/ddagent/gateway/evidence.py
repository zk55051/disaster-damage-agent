"""Offline evidence rendering and session-bound signed downloads."""

import hashlib
import hmac
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import anyio
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from ddagent.config import GatewayConfig
from ddagent.data.io import read_json
from ddagent.guards.answer import (
    NUMERIC,
    REF,
    AnswerLedger,
    effective_args,
    is_number,
    resolve_value,
    stat_sources,
)
from ddagent.hashing import canonical_json, sha256_file_uncached
from ddagent.ledger import store as disk
from ddagent.ledger.handles import HandleRegistry
from ddagent.raster.overlay import render_overlay, render_scene_preview
from ddagent.schemas.common import Scope
from ddagent.schemas.public_task import PublicTask
from ddagent.schemas.replay import EnvSnapshot
from ddagent.schemas.session import Session
from ddagent.schemas.submit import SubmitRecord

if TYPE_CHECKING:
    from ddagent.gateway.sessions import SessionStore

NOTICE = "数量为损毁连通区域数（非精确栋数）；面积为像元估算；仅供历史影像辅助核查，需人工复核"


def download_filename(task_id: str, key: str, suffix: str, step: int | None = None) -> str:
    """Name a download without exposing paths or copying unsafe receipt text."""
    def component(value: str, limit: int, fallback: str) -> str:
        return re.sub(r"[^A-Za-z0-9_-]+", "_", value)[:limit].strip("_") or fallback

    task = component(task_id, 120, "task")
    output = component(key, 80, "artifact")
    extension = suffix.lower() if suffix.lower() in {
        ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".geojson", ".json", ".csv", ".txt",
        ".gpkg", ".shp", ".zip", ".pdf", ".svg", ".html",
    } else ".bin"
    producer = f"_s{step}" if step is not None else ""
    filename = f"{task}{producer}_{output}{extension}"
    if len(filename) > 240:
        raise ValueError("download filename exceeds safe length")
    return filename


def scope_of(session: Session) -> Scope:
    return Scope(**{key: getattr(session, key) for key in Scope.model_fields})


def signing_secret(config: GatewayConfig) -> bytes:
    secret = os.environ.get(config.auth.signing_secret_env, "").encode("utf-8")
    if len(secret) < 32:
        raise ValueError("signing secret must contain at least 32 bytes")
    return secret


def signed_url(config: GatewayConfig, path: str, exp: int) -> str:
    signature = hmac.new(signing_secret(config), f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{path}?exp={exp}&sig={signature}"


def authorized(config: GatewayConfig, request) -> bool:
    params = request.query_params
    if len(params.getlist("exp")) != 1 or len(params.getlist("sig")) != 1:
        return False
    exp, signature = params["exp"], params["sig"]
    if not re.fullmatch(r"[0-9]{1,12}", exp) or not re.fullmatch(r"[0-9a-f]{64}", signature):
        return False
    if int(exp) <= int(time.time()):
        return False
    expected = hmac.new(signing_secret(config), f"{request.url.path}|{exp}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def public_tree(value: Any, store: "SessionStore", session: Session) -> Any:
    """No raw outputs, private paths, credentials, or other session receipts."""
    mapping = {r.abs_path: r.handle for r in store.inputs[session.session]}
    mapping.update({a.path: a.handle for a in store.artifacts[session.session].values()})
    secrets = [os.environ.get(name, "") for name in (store.gateway.auth.agent_token_env,
               store.gateway.auth.admin_token_env, store.gateway.auth.signing_secret_env)]

    def clean(item):
        if isinstance(item, dict):
            return {clean(k): clean(v) for k, v in item.items()}
        if isinstance(item, list):
            return [clean(v) for v in item]
        if isinstance(item, str):
            for secret in secrets:
                if secret:
                    item = item.replace(secret, "[redacted]")
            for path, handle in sorted(mapping.items(), key=lambda p: -len(p[0])):
                item = item.replace(path, handle)
            if re.search(r"[A-Za-z]:[\\/]|(?:^|\s)/(?:[^\s]+)|\\\\", item):
                return "[redacted path]"
        return item
    return clean(value)


def build(store: "SessionStore", session: Session, task: PublicTask, submission: SubmitRecord, env: EnvSnapshot, *,
          fallback_provenance: dict | None = None) -> str:
    directory = disk.child(store.directory(session), "evidence")
    directory.mkdir(exist_ok=False)
    registry, calls = store.artifacts[session.session], store.calls[session.session]
    # On live submission the current receipt is still in the transaction. A
    # replay may already contain its call, plus requests after closure.
    history = [r for r in store.submits[session.session] if r.seq < submission.seq]
    agent_receipts = sum(r.submitted_by == "agent" for r in history)
    for index, call in enumerate(calls):
        if call.tool == "gateway.task_submit_answer" and (call.observation.get("result") or {}).get("verdict"):
            if agent_receipts == 0:
                calls = calls[:index]
                break
            agent_receipts -= 1
    ledger = AnswerLedger(HandleRegistry(store.inputs[session.session], registry), store.contracts.tools,
                          scope_of(session), task.metadata)
    by_id = {c.call_id: c for c in calls if c.status == "SUCCEEDED" and c.scope == scope_of(session)}
    masks, visited = set(), set()

    def visit_handle(handle):
        if handle in visited:
            return
        visited.add(handle)
        artifact = registry.get(handle)
        if artifact is None:
            return
        if artifact.kind == "raster_mask":
            masks.add(handle)
        visit_call(by_id.get(artifact.call_id))
        for edge in artifact.inputs:
            visit_handle(edge.handle)

    def visit_call(call):
        if call is None or call.call_id in visited:
            return
        visited.add(call.call_id)
        for handle in call.outputs:
            visit_handle(handle)
        if call.tool == "calc.div" and not ledger.tools[call.tool].scalar_flow:
            args = effective_args(call)
            for name in ("a", "b"):
                for origin in stat_sources(args.get(name), call.step_idx, ledger, calls):
                    visit_call(origin)
        for value in call.llm_raw_args.values():
            if isinstance(value, str):
                if value in registry:
                    visit_handle(value)
                elif REF.fullmatch(value):
                    try:
                        _, origin = resolve_value(value, calls, scope_of(session))
                        visit_call(origin)
                    except ValueError:
                        pass

    def refs(value):
        if isinstance(value, dict):
            for item in value.values():
                refs(item)
        elif isinstance(value, str) and REF.fullmatch(value):
            try:
                _, origin = resolve_value(value, calls, scope_of(session))
                visit_call(origin)
            except ValueError:
                pass
    refs(submission.evidence)
    refs(submission.answer)
    measurements = []

    def add_measurement(name, value, ref):
        if isinstance(value, dict):
            for key, item in value.items():
                add_measurement(f"{name}.{key}", item, ref.get(key) if isinstance(ref, dict) else None)
            return
        row = {"field": name, "value": value, "ref": ref, "step": None, "tool": None, "receipt_value": None}
        if isinstance(ref, str) and REF.fullmatch(ref):
            try:
                actual, origin = resolve_value(ref, calls, ledger.scope)
                if is_number(actual):
                    row.update(step=origin.step_idx, tool=origin.tool, receipt_value=actual)
            except ValueError:
                pass
        measurements.append(row)

    for name, kind in task.answer_fields.items():
        if kind in NUMERIC:
            add_measurement(name, submission.answer.get(name), (submission.evidence or {}).get(name))
    overlays, scenes, downloads = [], [], {}
    exp = int(time.time()) + store.gateway.auth.signed_url_ttl_s
    for source in sorted(store.inputs[session.session], key=lambda item: (item.role != "pre_image", item.handle)):
        if (source.role not in {"pre_image", "post_image"} or source.declared.modality != "optical"
                or source.file.bands is None or source.file.bands < 3):
            continue
        original = disk.child(store.paths.data_public,
                              *Path(source.abs_path).relative_to(store.paths.data_public).parts)
        if sha256_file_uncached(original) != source.sha256:
            raise ValueError("scene preview source differs from receipt")
        name = "scene-" + source.role
        path = disk.child(directory, name + ".png")
        render_scene_preview(original, path)
        downloads[name] = {"filename": path.name, "sha256": sha256_file_uncached(path)}
        scenes.append({"handle": source.handle, "role": source.role, "sha256": source.sha256,
                       "url": signed_url(store.gateway, f"/artifacts/{session.session}/{name}", exp)})
    for handle in sorted(masks):
        artifact = registry[handle]
        source = next((r for r in store.inputs[session.session] if r.handle == artifact.grid_source), None)
        if source is None:
            raise ValueError("mask grid source is unavailable")
        mask = disk.child(store.directory(session), *Path(artifact.path).relative_to(store.directory(session)).parts)
        pre = disk.child(store.paths.data_public, *Path(source.abs_path).relative_to(store.paths.data_public).parts)
        if sha256_file_uncached(mask) != artifact.sha256 or sha256_file_uncached(pre) != source.sha256:
            raise ValueError("overlay source differs from receipt")
        name = "overlay-" + handle[1:].replace(".", "-")
        path = disk.child(directory, name + ".png")
        render_overlay(pre, mask, path)
        downloads[name] = {"filename": path.name, "sha256": sha256_file_uncached(path)}
        url = signed_url(store.gateway, f"/artifacts/{session.session}/{name}", exp)
        overlays.append({"handle": handle, "url": url})
    disk.write_json(disk.child(directory, "downloads.json"), downloads)
    bundle = {"session": session.session, "scope": scope_of(session).model_dump(),
        "group": session.group, "profile": session.profile, "question": task.question,
        "event_id": task.event_id, "review_note": task.metadata.get("review_note"), "measurements": measurements,
        "submissions": [{key: value for key, value in r.model_dump(mode="json", by_alias=True).items()
                         if key != "evidence_url"} for r in [*history, submission]],
        "inputs": [{"handle": r.handle, "role": r.role, "sha256": r.sha256,
                    "declared": r.declared.model_dump(mode="json"), "file": r.file.model_dump(mode="json")}
                   for r in store.inputs[session.session]],
        "calls": [{"step": c.step_idx, "tool": c.tool, "status": c.status,
                   "args": {**(c.resolved_args or c.llm_raw_args)},
                   "requested_args": c.llm_raw_args, "resolved_args": c.resolved_args,
                   "executed": c.executed, "cache_hit": c.metrics.cache_hit,
                   "error": c.observation.get("error"),
                   **({"scalar_bindings": [b.model_dump(mode="json") for b in c.bindings]}
                      if store.contracts.tools.get(c.tool) and store.contracts.tools[c.tool].scalar_flow else {}),
                   "events": [e.model_dump(mode="json") for e in c.guard_events],
                   "shadow_events": [e.model_dump(mode="json") for e in c.shadow_events],
                   "result": c.observation.get("result")} for c in calls],
        "artifacts": [{"handle": a.handle, "sha256": a.sha256, "kind": a.kind,
                       "class_schema": a.class_schema, "step": a.producer.step_idx,
                       "tool": a.producer.tool, "valid_empty": a.valid_empty,
                       "inputs": [e.handle for e in a.inputs], "shape": a.shape,
                       "value_set": a.value_set, "grid_source": a.grid_source,
                       "url": signed_url(store.gateway, f"/artifacts/{session.session}/{quote(a.handle, safe='@.')}", exp)}
                      for a in registry.values()],
        **({"scalar_constants": task.metadata.get("scalar_constants", {})}
           if any(t.scalar_flow for t in store.contracts.tools.values()) else {}),
        "answer": submission.answer, "evidence": submission.evidence, "verdict": submission.verdict,
        **({"fallback_provenance": fallback_provenance} if fallback_provenance is not None else {}),
        "events": [e.model_dump(mode="json") for e in submission.events],
        "shadow_events": [e.model_dump(mode="json") for e in submission.shadow_events],
        "env": env.model_dump(mode="json"), "notice": NOTICE,
        "attribution": ["Built with DINOv3"] + (["© OpenStreetMap contributors"] if
            any(r.role == "vector_layer" and "osm" in (r.handle + r.rel_path).lower()
                for r in store.inputs[session.session]) else []), "overlays": overlays, "scenes": scenes}
    # Do not ask a text sanitizer to infer trust from an URL prefix. Add only
    # these locally generated, receipt-bound URLs AFTER cleaning untrusted data.
    artifact_urls = {a["handle"]: a.pop("url") for a in bundle["artifacts"]}
    overlay_urls = {a["handle"]: a.pop("url") for a in bundle["overlays"]}
    scene_urls = {a["handle"]: a.pop("url") for a in bundle["scenes"]}
    bundle = public_tree(bundle, store, session)
    for artifact in bundle["artifacts"]:
        artifact["url"] = artifact_urls[artifact["handle"]]
    for overlay in bundle["overlays"]:
        overlay["url"] = overlay_urls[overlay["handle"]]
    for scene in bundle["scenes"]:
        scene["url"] = scene_urls[scene["handle"]]
    disk.write_json(disk.child(directory, "bundle.json"), bundle)
    template = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                           autoescape=True, undefined=StrictUndefined).get_template("evidence.html.j2")
    html = template.render(bundle=bundle, answer_json=canonical_json(bundle["answer"]),
                           evidence_json=canonical_json(bundle["evidence"]))
    disk.write_bytes(disk.child(directory, "index.html"), html.encode("utf-8"))
    return store.gateway.server.public_base_url.rstrip("/") + signed_url(
        store.gateway, f"/evidence/{session.session}", exp)


def routes(store: "SessionStore") -> list[Route]:
    async def serve(request):
        try:
            if not authorized(store.gateway, request):
                return JSONResponse({"error": "invalid or expired signature"}, status_code=403)
            session = store.get(request.path_params["session"])
            if session is None:
                return JSONResponse({"error": "unavailable evidence"}, status_code=404)
            async with store.locks[session.session]:
                def read():
                    directory = store.directory(session)
                    if (session.state not in {"submitted", "closed"} or
                            disk.child(directory, "answer_pending.json").exists() or
                            disk.child(directory, "output_pending.json").exists()) or not any(
                            s.verdict != "rejected" for s in store.submits[session.session]):
                        raise ValueError("uncommitted evidence")
                    if "handle" not in request.path_params:
                        return (disk.child(directory, "evidence", "index.html").read_bytes(),
                                "text/html; charset=utf-8", None)
                    handle = request.path_params["handle"]
                    artifact = store.artifacts[session.session].get(handle)
                    if artifact:
                        path = disk.child(directory, *Path(artifact.path).relative_to(directory).parts)
                        digest = artifact.sha256
                        media = {".png": "image/png", ".geojson": "application/geo+json"}.get(
                            path.suffix.lower(), "application/octet-stream")
                        filename = download_filename(session.task_id, artifact.output_key, path.suffix,
                                                     artifact.producer.step_idx)
                    else:
                        item = read_json(disk.child(directory, "evidence", "downloads.json"))[handle]
                        path = disk.child(directory, "evidence", item["filename"])
                        digest, media = item["sha256"], "image/png"
                        overlay = re.fullmatch(r"overlay-s([0-9]+)-([A-Za-z0-9_-]+)", handle)
                        filename = download_filename(session.task_id, overlay[2] + "_overlay", path.suffix,
                                                     int(overlay[1])) if overlay else download_filename(
                                                         session.task_id, handle.replace("-", "_"), path.suffix)
                    payload = path.read_bytes()
                    from ddagent.hashing import sha256_bytes
                    if sha256_bytes(payload) != digest:
                        raise ValueError("download differs from receipt")
                    return payload, media, filename
                payload, media, filename = await anyio.to_thread.run_sync(read)
                headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                           "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'"}
                if filename is not None:
                    disposition = "inline" if media == "image/png" else "attachment"
                    headers["Content-Disposition"] = (
                        f'{disposition}; filename="{filename}"; filename*=UTF-8\'\'{quote(filename, safe="")}')
                return HTMLResponse(payload, headers=headers) if media.startswith("text/html") else Response(
                    payload, media_type=media, headers=headers)
        except (OSError, ValueError, KeyError, TypeError):
            return JSONResponse({"error": "unavailable evidence"}, status_code=404)
    return [Route("/evidence/{session}", serve, methods=["GET"]),
            Route("/artifacts/{session}/{handle}", serve, methods=["GET"])]
