"""Browser-owned loopback workbench sessions. Capabilities and chat history stay in memory."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import anyio
from jinja2 import Environment, FileSystemLoader
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException
from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from ddagent.agent.llm import LLMError
from ddagent.gateway.evidence import signed_url
from ddagent.ops.redact import redact
from ddagent.product.cases import CASE_ID
from ddagent.product.health import HealthRejected, read_health, read_preprocess
from ddagent.product.spatial import MAX_OUTLINE_BYTES
from ddagent.product.upload import (
    MAX_REQUEST,
    PRIVATE_HEADERS,
    _admin,
    _LimitedForm,
    _UploadLimit,
    loopback_origin,
)

COOKIE = "ddagent_workbench"
SESSION_TTL = 8 * 3600
TEMPLATE = Environment(autoescape=True, loader=FileSystemLoader(Path(__file__).parents[1] / "gateway/templates"))
UPLOAD_HINTS = {
    "两期影像尺寸、CRS 或仿射网格不一致": "两期影像网格不一致，请选择同一区域、同一网格的两期影像。",
    "图像尺寸须介于 1 至 8192 像元之间": "影像最长边须在 8192 像元以内。",
    "两期影像没有共同有效覆盖范围": "两期影像缺少共同的有效范围，请重新选取。",
    "重采样后没有完整的共同有效像元": "重采样后缺少共同有效像元，请补充更大范围的影像。",
    "建筑轮廓需要带地理参考的双期 GeoTIFF。": "建筑轮廓需要带地理参考的双期 GeoTIFF。",
    "建筑轮廓超过 2 MiB。": "建筑轮廓超过 2 MiB。",
    "建筑轮廓须为 WGS84 GeoJSON，每栋一个互不重叠的有效面，最多 2000 栋。": "请检查建筑轮廓的坐标、面几何与重叠情况，最多支持 2000 栋。",
    "请补充或确认地面分辨率 GSD（正数，米/像元）；GeoTIFF 可自动带出。": "请填写已确认的地面分辨率（米/像元），或上传带有效地理参考的 GeoTIFF。",
}


class WorkbenchSetupRequired(RuntimeError):
    """A safe operator-facing startup instruction, with no URL or credential value."""


@dataclass
class Conversation:
    rows: list[dict] = field(default_factory=list)
    last_report: str | None = None


@dataclass
class BrowserSession:
    until: float
    approved: bool
    conversations: dict[str, Conversation] = field(default_factory=dict)
    reports: set[str] = field(default_factory=set)
    phase: str = "idle"
    detail: str = ""
    busy: bool = False


_current: ContextVar[BrowserSession | None] = ContextVar("workbench_browser", default=None)


def report_progress(phase: str, detail: str) -> None:
    """Report an observed job step from the in-process agent without exporting session state."""
    session = _current.get()
    if session and phase in {"idle", "preprocess", "registered", "agent", "report", "blocked", "error"}:
        session.phase, session.detail = phase, redact(detail)[:200]


def owns_report(request: Request, token: str) -> bool:
    workbench = getattr(request.app.state, "workbench", None)
    session = workbench.authorized(request) if workbench is not None else None
    return bool(session and token in session.reports)


def embed_headers(request: Request, token: str, headers: dict) -> dict:
    if not owns_report(request, token):
        return headers
    return {**headers, "Content-Security-Policy": headers["Content-Security-Policy"].replace(
        "frame-ancestors 'none'", "frame-ancestors 'self'")}


def _json(data: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers=PRIVATE_HEADERS)


def _error(message: str, status: int) -> JSONResponse:
    return _json({"error": message}, status)


def _identity(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def _body(request, allowed: set[str], limit=24576):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise ValueError("请以 JSON 对象提交")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            raise _UploadLimit("请求内容过大")
        raw.extend(chunk)
    payload = json.loads(raw)
    if not isinstance(payload, dict) or set(payload) != allowed:
        raise ValueError("请求字段不符")
    return payload


def _cookie(response, value, age):
    response.set_cookie(COOKIE, value, path="/", max_age=age, httponly=True, samesite="strict")
    return response


class Workbench:
    def __init__(self, runtime, config, admin: bytes):
        self.runtime, self.config, self.admin = runtime, config, admin
        raw = os.environ.pop("DDA_WORKBENCH_TICKET", "")
        self.ticket = _identity(raw) if len(raw) >= 32 else None
        self.ticket_until = time.monotonic() + 600
        self.sessions: dict[str, BrowserSession] = {}
        self.pairs: dict[str, str] = {}

    def _expire(self):
        now = time.monotonic()
        self.sessions = {key: session for key, session in self.sessions.items() if session.until > now}
        self.pairs = {key: value for key, value in self.pairs.items() if value in self.sessions}

    def authorized(self, request):
        if not loopback_origin(request):
            return None
        session = self.sessions.get(_identity(request.cookies.get(COOKIE, "")))
        return session if session and session.approved and session.until > time.monotonic() else None

    def _new_session(self, approved: bool, age: int):
        key = secrets.token_urlsafe(32)
        self.sessions[_identity(key)] = BrowserSession(time.monotonic() + age, approved)
        return key

    async def page(self, request):
        nonce = secrets.token_urlsafe(18)
        policy = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
                  "connect-src 'self'; img-src 'self' data: blob:; frame-src 'self'; frame-ancestors 'none'; "
                  "form-action 'self'; base-uri 'none'")
        from ddagent.product.brand import PRODUCT_NAME

        html = TEMPLATE.get_template("workbench.html.j2").render(nonce=nonce, product_name=PRODUCT_NAME)
        return HTMLResponse(html, headers={**PRIVATE_HEADERS, "Content-Security-Policy": policy,
                                          "Referrer-Policy": "strict-origin"})

    async def exchange(self, request):
        payload = await _body(request, {"ticket"}, 512)
        ticket = payload["ticket"]
        if (self.ticket is None or time.monotonic() >= self.ticket_until or not isinstance(ticket, str)
                or not hmac.compare_digest(_identity(ticket), self.ticket)):
            return _error("启动授权已过期或已使用，请重新配对。", 403)
        self.ticket = None
        return _cookie(_json({"approved": True}), self._new_session(True, SESSION_TTL), SESSION_TTL)

    async def pair(self, request):
        await _body(request, set(), 128)
        if len(self.sessions) >= 64:
            return _error("待配对页面过多，请稍后重试。", 429)
        pair = secrets.token_hex(8)
        key = self._new_session(False, 600)
        self.pairs[pair] = _identity(key)
        command = f"ddagent case authorize-workbench --gateway-url {loopback_origin(request)} --pair {pair}"
        return _cookie(_json({"pair": pair, "command": command}), key, SESSION_TTL)

    async def approve(self, request):
        if not _admin(request, self.admin):
            return _error("需要本机管理授权", 403)
        key = self.pairs.pop(request.path_params["pair"], None)
        session = self.sessions.get(key)
        if not session:
            return _error("配对编号无效或已过期", 404)
        session.approved, session.until = True, time.monotonic() + SESSION_TTL
        return _json({"approved": True})

    def _cases(self):
        rows = []
        for case_id in self.runtime.registry.ids():
            executor = self.runtime.executors.get(case_id)
            case = executor.sessions.case if executor else self.runtime.registry.open(case_id)
            rows.append({"case_id": case.case_id, "name": case.name, "source": case.source, "gsd_m": case.gsd_m})
        return rows

    async def cases(self, request):
        return _json({"cases": await anyio.to_thread.run_sync(self._cases)})

    async def progress(self, request):
        session = _current.get()
        return _json({"phase": session.phase, "detail": session.detail})

    async def upload(self, request):
        if request.headers.get("content-type", "").split(";")[0].lower() != "multipart/form-data":
            return _error("请上传两期影像表单", 415)
        if int(request.headers.get("content-length", 0)) > MAX_REQUEST + MAX_OUTLINE_BYTES:
            raise _UploadLimit("上传超过大小上限")

        async def chunks():
            received = 0
            async for chunk in request.stream():
                received += len(chunk)
                if received > MAX_REQUEST + MAX_OUTLINE_BYTES:
                    raise _UploadLimit("上传超过大小上限")
                yield chunk

        parser = _LimitedForm(request.headers, chunks(), max_files=3, max_fields=7, max_part_size=2048)
        parser.file_limits = {"footprints": MAX_OUTLINE_BYTES}
        try:
            report_progress("preprocess", "正在接收双期影像并检查分辨率、有效域和配准。")
            fields = await parser.parse()
            required = {"pre", "post"}
            optional = {"name", "source", "gsd", "pre_date", "post_date", "footprints"}
            if (not required <= set(fields) <= required | optional or len(fields.multi_items()) != len(fields)
                    or not all(isinstance(fields[k], UploadFile) for k in required)):
                raise ValueError("需各提交一幅灾前和灾后影像")
            before, after = fields["pre"], fields["post"]
            footprints = fields.get("footprints")
            if footprints is not None and not isinstance(footprints, UploadFile):
                raise ValueError("建筑轮廓须上传为 GeoJSON 文件")
            case = await anyio.to_thread.run_sync(partial(
                self.runtime.registry.create_files, before.file, before.filename, after.file, after.filename,
                name=fields.get("name") or "上传案例", source=fields.get("source") or "用户上传",
                gsd=float(fields["gsd"]) if fields.get("gsd") else None,
                pre_date=fields.get("pre_date"), post_date=fields.get("post_date"),
                footprints=footprints.file if footprints else None))
            health = await anyio.to_thread.run_sync(read_health, case)
            receipt = await anyio.to_thread.run_sync(read_preprocess, case)
            report_progress("registered", "体检通过，案例已登记。")
            return _json({"case_id": case.case_id, "name": case.name, "health": health, "preprocess": receipt}, 201)
        except HealthRejected as exc:
            report_progress("blocked", exc.card["advice"])
            return _json({"error": "影像体检红灯", "health": exc.card}, 422)
        finally:
            for stream in parser._files_to_close_on_error:
                stream.close()

    async def _known(self, case_id):
        if (not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id)
                or case_id not in await anyio.to_thread.run_sync(self.runtime.registry.ids)):
            raise KeyError("案例不存在")

    def _links(self, token):
        if not token:
            return {"report_url": None, "review_url": None}
        path = f"/reports/{token}"
        exp = int(time.time()) + 1800
        return {"report_url": signed_url(self.config, path, exp), "review_url": signed_url(self.config, path + "/review", exp)}

    def _history(self, conversation):
        return {"history": [{"role": row["role"], "content": row["content"]} for row in conversation.rows],
                **self._links(conversation.last_report)}

    async def history(self, request):
        case_id = request.path_params["case_id"]
        await self._known(case_id)
        thread = _current.get().conversations.get(case_id, Conversation())
        return _json(self._history(thread))

    async def trust(self, request):
        from ddagent.product.workbench_agent import case_trust

        case_id = request.path_params["case_id"]
        await self._known(case_id)
        thread = _current.get().conversations.get(case_id, Conversation())
        return _json(await anyio.to_thread.run_sync(case_trust, self.runtime, case_id, thread.last_report))

    def _verify_report(self, case_id, token):
        from ddagent.product.report_http import _files, _read

        store = self.runtime.find_store(token)
        session = store.get(token) if store else None
        if not session or store.case.case_id != case_id or session.task_id != case_id + "_task0":
            raise ValueError("报告与当前案例不符")
        receipt = json.loads(_read(store, session, _files(store, session), "receipt.json"))
        if receipt["case_id"] != case_id or not receipt["complete"]:
            raise ValueError("报告尚未完成")

    async def chat(self, request):
        from ddagent.product.workbench_agent import answer_case

        payload = await _body(request, {"case_id", "question"})
        case_id, question = payload["case_id"], payload["question"]
        await self._known(case_id)
        browser = _current.get()
        private = (request.cookies.get(COOKIE, ""), *browser.reports)
        if (not isinstance(question, str) or not question.strip() or len(question) > 4000
                or redact(question, secrets=tuple(s for s in private if s)) != question):
            return _error("提问须为 1–4000 字的普通文本", 400)
        thread = browser.conversations.setdefault(case_id, Conversation())
        report_progress("agent", "正在分析当前案例问题并调度工具。")
        result = await answer_case(self.runtime, self.config, case_id, question.strip(), list(thread.rows[-24:]))
        session = result.get("session")
        if session:
            await anyio.to_thread.run_sync(self._verify_report, case_id, session)
            browser.reports.add(session)
            thread.last_report = session
        answer = redact(str(result["answer"]), secrets=tuple(s for s in (*private, session) if s))
        thread.rows.extend([{"role": "user", "content": question.strip()},
                            {"role": "assistant", "content": answer, "session": thread.last_report}])
        report_progress("report" if thread.last_report else "idle",
                        "已核验本案报告，可查看报告并继续复核。" if thread.last_report else "本轮对话已完成。")
        return _json({"answer": answer, "status": result.get("status"), **self._history(thread)})

    def routes(self):
        definitions = [("", self.page, "GET"), ("/session", self.exchange, "POST"), ("/pair", self.pair, "POST"),
                       ("/pair/{pair}", self.approve, "POST"), ("/cases", self.cases, "GET"),
                       ("/upload", self.upload, "POST"), ("/chat", self.chat, "POST"),
                       ("/progress", self.progress, "GET"), ("/cases/{case_id}/history", self.history, "GET"),
                       ("/cases/{case_id}/trust", self.trust, "GET")]

        def guarded(handler):
            async def call(request):
                origin = loopback_origin(request)
                if not origin or (request.method == "POST" and handler != self.approve
                                  and request.headers.getlist("origin") != [origin]):
                    return _error("需要本机同源工作台", 403)
                self._expire()
                session = self.authorized(request)
                if handler not in (self.page, self.exchange, self.pair, self.approve) and not session:
                    return _error("请从本机启动器打开工作台或完成本机授权", 403)
                job = handler in (self.chat, self.upload)
                if job and session.busy:
                    return _error("当前操作尚未结束", 409)
                if job:
                    session.busy = True
                binding = _current.set(session)
                try:
                    return await handler(request)
                except _UploadLimit:
                    report_progress("error", "上传或请求体超过大小限制。")
                    return _error("请求过大", 413)
                except (ValueError, TypeError, MultiPartException, ClientDisconnect, RecursionError) as exc:
                    report_progress("error", "请核对表单、影像与地面分辨率。")
                    message = UPLOAD_HINTS.get(str(exc), "请核对文件格式、影像尺度和登记表单。") if handler == self.upload else "请求或案例证据无效"
                    return _error(message, 400)
                except KeyError:
                    if job:
                        report_progress("error", "找不到本次操作对应的案例或记录。")
                    return _error("案例或作业记录不存在", 404)
                except WorkbenchSetupRequired:
                    message = "请在启动器的受保护星号框输入贵阳一 MaaS Key。"
                    report_progress("blocked", message)
                    return _error(message, 503)
                except LLMError as exc:
                    limit = exc.code == "n18_budget_limit"
                    message = "本次调用将超出工作台预算，已停止发送。" if limit else "华为云 MaaS 本次请求未完成。"
                    report_progress("blocked" if limit else "error", message)
                    code = exc.code if exc.code in {"invalid_case_open", "n18_budget_limit", "timeout", "connection",
                                                     "deadline", "http_400", "http_401", "http_403", "http_429"} else "provider_error"
                    return _json({"error": message, "model_error_code": code}, 429 if limit else 503)
                except (OSError, RuntimeError):
                    report_progress("error", "本次作业未完成，请检查本机资源或模型连接。")
                    return _error("本机资源或模型连接不可用", 503)
                finally:
                    _current.reset(binding)
                    if job:
                        session.busy = False
            return call

        return [Route("/workbench" + path, guarded(handler), methods=[method]) for path, handler, method in definitions]
