"""Private session, fallback, usage and close APIs."""

import json
from collections.abc import Callable
from typing import Literal, Self
from urllib.parse import urlsplit

import anyio
from pydantic import ValidationError, model_validator
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ddagent.gateway.fallback_provenance import LAST_SUBMIT, derive_last_submit
from ddagent.gateway.sessions import NewSession, SessionConflict, SessionStore
from ddagent.gateway.submission import submit
from ddagent.hashing import canonical_json
from ddagent.ledger import store as disk
from ddagent.schemas.common import CallId, FixedModel
from ddagent.schemas.replay import LlmUsage, RunIndexLine


class CloseSession(FixedModel):
    reason: Literal["done", "deadline", "infra_aborted", "aborted"]
    detail: str = ""


class FallbackSubmit(FixedModel):
    answer: dict | None = None
    evidence: dict | None = None
    raw_text: str = ""
    strategy: Literal["fallback_from_last_submit"] | None = None
    source_call_id: CallId | None = None

    @model_validator(mode="after")
    def valid_selection(self) -> Self:
        if self.strategy is None:
            if not isinstance(self.answer, dict) or self.source_call_id is not None:
                raise ValueError("legacy fallback requires an answer and no source selection")
        elif self.source_call_id is None or ("answer" in self.model_fields_set and self.answer is None):
            raise ValueError("last-submit fallback requires a source call and optional object answer")
        return self


def routes(store: SessionStore | None, *, find_case_store: Callable[[str], SessionStore | None] | None = None
           ) -> list[Route]:
    def for_session(endpoint):
        async def scoped(request: Request):
            target = find_case_store(request.path_params["session"]) if find_case_store is not None else store
            if target is None:
                return JSONResponse({"error": "unknown session"}, status_code=404)
            return await endpoint(request, target)
        return scoped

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

    async def get(request: Request, store: SessionStore):
        session = store.get(request.path_params["session"])
        if session is None:
            return JSONResponse({"error": "unknown session"}, status_code=404)
        async with store.locks[session.session]:
            await anyio.to_thread.run_sync(store.expire, session)
            return JSONResponse(session.model_dump(mode="json"))

    async def close(request: Request, store: SessionStore):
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
                provenance = None
                answer, refs = store.redact(payload.answer), store.redact(payload.evidence)
                if payload.strategy == LAST_SUBMIT:
                    selected = derive_last_submit(session, store.calls[session.session], store.submits[session.session],
                                                  payload.source_call_id)
                    for name, supplied, expected in (("answer", answer, selected.answer),
                                                       ("evidence", refs, selected.evidence)):
                        if name in payload.model_fields_set and canonical_json(supplied) != canonical_json(expected):
                            raise ValueError("fallback object differs from the selected source")
                    answer, refs, provenance = selected.answer, selected.evidence, selected.provenance
                receipt, _ = await anyio.to_thread.run_sync(partial(submit, store, session,
                    answer, refs, submitted_by="fallback", raw_text=payload.raw_text,
                    fallback_provenance=provenance))
                response = receipt.model_dump(mode="json", by_alias=True)
                if provenance is not None:
                    response["fallback_provenance"] = provenance
                return JSONResponse(response)
        except (ValueError, ValidationError, KeyError, TypeError):
            return JSONResponse({"error": "invalid fallback submission"}, status_code=400)
        except OSError:
            return JSONResponse({"error": "submission storage unavailable"}, status_code=503)

    async def usage(request: Request, store: SessionStore):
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

    session_routes = [Route("/admin/sessions/{session}", for_session(get), methods=["GET"]),
                      Route("/admin/sessions/{session}/close", for_session(close), methods=["POST"]),
                      Route("/admin/sessions/{session}/llm_usage", for_session(usage), methods=["POST"])]
    if find_case_store is not None:
        return session_routes
    return [Route("/admin/sessions", create, methods=["POST"]), *session_routes,
            Route("/admin/sessions/{session}/fallback_submit", fallback, methods=["POST"]),
            Route("/admin/runs/{run_id}/index", index, methods=["GET"])]
