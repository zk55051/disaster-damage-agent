"""Private session, fallback, usage and close APIs."""

import json
from typing import Literal
from urllib.parse import urlsplit

import anyio
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ddagent.gateway.sessions import NewSession, SessionConflict, SessionStore
from ddagent.gateway.submission import submit
from ddagent.ledger import store as disk
from ddagent.schemas.common import FixedModel
from ddagent.schemas.replay import LlmUsage, RunIndexLine


class CloseSession(FixedModel):
    reason: Literal["done", "deadline", "infra_aborted", "aborted"]
    detail: str = ""


class FallbackSubmit(FixedModel):
    answer: dict
    evidence: dict | None = None
    raw_text: str = ""


def routes(store: SessionStore) -> list[Route]:
    async def create(request: Request):
        try:
            payload = NewSession.model_validate(await request.json())
            session, context = await store.create(payload)
            binding_file = disk.child(store.directory(session), "preregistration_binding.json")
            from ddagent.data.io import read_json

            return JSONResponse({"session": session.session, "attempt_id": session.attempt_id,
                                 "deadline_at": session.deadline_at, "profile": session.profile,
                                 "context": context,
                                 "preregistration": read_json(binding_file) if binding_file.exists() else None}, status_code=201)
        except SessionConflict:
            return JSONResponse({"error": "scope conflict or preregistration gate failed"}, status_code=409)
        except (ValueError, ValidationError, KeyError, TypeError):
            return JSONResponse({"error": "invalid session request or public manifest"}, status_code=400)
        except OSError:
            return JSONResponse({"error": "session storage unavailable"}, status_code=503)

    async def get(request: Request):
        session = store.get(request.path_params["session"])
        if session is None:
            return JSONResponse({"error": "unknown session"}, status_code=404)
        async with store.locks[session.session]:
            await anyio.to_thread.run_sync(store.expire, session)
            return JSONResponse(session.model_dump(mode="json"))

    async def close(request: Request):
        try:
            payload = CloseSession.model_validate(await request.json())
            session = await store.close(request.path_params["session"], payload.reason)
            if session is None:
                return JSONResponse({"error": "unknown session"}, status_code=404)
            return JSONResponse({"session": session.session, "state": session.state,
                                 "replay_record_path": str(disk.child(store.directory(session), "replay_record.json"))})
        except (ValueError, ValidationError, TypeError):
            return JSONResponse({"error": "invalid close request"}, status_code=400)
        except OSError:
            return JSONResponse({"error": "session storage unavailable"}, status_code=503)

    async def index(request: Request):
        try:
            directory = disk.child(store.paths.runs_root, request.path_params["run_id"])
            path = disk.child(directory, "index.jsonl")
            content = await anyio.Path(path).read_text(encoding="utf-8") if path.exists() else ""
            entries = [RunIndexLine.model_validate_json(line).model_dump(mode="json") for line in content.splitlines()]
            return JSONResponse({"sessions": entries})
        except (ValueError, OSError, json.JSONDecodeError):
            return JSONResponse({"error": "invalid run or index"}, status_code=400)

    async def fallback(request: Request):
        try:
            payload = FallbackSubmit.model_validate(await request.json())
            session = store.get(request.path_params["session"])
            if session is None:
                return JSONResponse({"error": "unknown session"}, status_code=404)
            async with store.locks[session.session]:
                if await anyio.to_thread.run_sync(store.expire, session):
                    return JSONResponse({"error": "session is not open"}, status_code=409)
                from functools import partial
                receipt, _ = await anyio.to_thread.run_sync(partial(submit, store, session,
                    store.redact(payload.answer), store.redact(payload.evidence), submitted_by="fallback",
                    raw_text=payload.raw_text))
                return JSONResponse(receipt.model_dump(mode="json", by_alias=True))
        except (ValueError, ValidationError, KeyError, TypeError):
            return JSONResponse({"error": "invalid fallback submission"}, status_code=400)
        except OSError:
            return JSONResponse({"error": "submission storage unavailable"}, status_code=503)

    async def usage(request: Request):
        try:
            raw = await request.json()
            if isinstance(raw, dict) and raw.get("base_url_host") is not None:
                value = raw["base_url_host"]
                raw["base_url_host"] = urlsplit(value if "://" in value else "//" + value).hostname
            payload = LlmUsage.model_validate(store.redact(raw))
            session = store.get(request.path_params["session"])
            if session is None:
                return JSONResponse({"error": "unknown session"}, status_code=404)
            async with store.locks[session.session]:
                # A deadline may already have expired the session (e.g. GET or
                # a final tool call). Known usage still belongs in its first
                # ReplayRecord. A committed close is immutable in every state.
                closed = disk.child(store.directory(session), "replay_record.json").exists()
                if closed or session.state not in {"open", "submitted", "expired"}:
                    return JSONResponse({"error": "session has already ended"}, status_code=409)
                await anyio.to_thread.run_sync(disk.write_json, disk.child(store.directory(session), "llm_usage.json"),
                                              payload.model_dump(mode="json"))
                store.usage[session.session] = payload
                return JSONResponse(payload.model_dump(mode="json"))
        except (ValueError, ValidationError, KeyError, TypeError):
            return JSONResponse({"error": "invalid LLM usage"}, status_code=400)
        except OSError:
            return JSONResponse({"error": "usage storage unavailable"}, status_code=503)

    return [Route("/admin/sessions", create, methods=["POST"]),
            Route("/admin/sessions/{session}", get, methods=["GET"]),
            Route("/admin/sessions/{session}/close", close, methods=["POST"]),
            Route("/admin/sessions/{session}/fallback_submit", fallback, methods=["POST"]),
            Route("/admin/sessions/{session}/llm_usage", usage, methods=["POST"]),
            Route("/admin/runs/{run_id}/index", index, methods=["GET"])]
