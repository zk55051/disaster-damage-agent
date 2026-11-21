"""Private session API; submission/evidence remain explicitly unimplemented."""

import json
from typing import Literal

import anyio
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ddagent.gateway.sessions import NewSession, SessionConflict, SessionStore
from ddagent.ledger import store as disk
from ddagent.schemas.common import FixedModel
from ddagent.schemas.replay import RunIndexLine


class CloseSession(FixedModel):
    reason: Literal["done", "deadline", "infra_aborted", "aborted"]
    detail: str = ""


def routes(store: SessionStore) -> list[Route]:
    async def create(request: Request):
        try:
            payload = NewSession.model_validate(await request.json())
            session, context = await store.create(payload)
            return JSONResponse({"session": session.session, "attempt_id": session.attempt_id,
                                 "deadline_at": session.deadline_at, "profile": session.profile,
                                 "context": context}, status_code=201)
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
            # No fabricated replay_record_path: T10 adds ReplayRecord.
            return JSONResponse({"session": session.session, "state": session.state})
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

    async def unimplemented(request: Request):
        return JSONResponse({"error": "not implemented yet (T10)"}, status_code=501)

    return [Route("/admin/sessions", create, methods=["POST"]),
            Route("/admin/sessions/{session}", get, methods=["GET"]),
            Route("/admin/sessions/{session}/close", close, methods=["POST"]),
            Route("/admin/sessions/{session}/fallback_submit", unimplemented, methods=["POST"]),
            Route("/admin/sessions/{session}/llm_usage", unimplemented, methods=["POST"]),
            Route("/admin/runs/{run_id}/index", index, methods=["GET"]),
            Route("/evidence/{session}", unimplemented, methods=["GET"]),
            Route("/artifacts/{session}/{handle}", unimplemented, methods=["GET"])]
