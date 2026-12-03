"""Loopback-only intake. Browser pairing keeps the admin token outside the page."""

import hmac
import secrets
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

import anyio
from jinja2 import Environment, FileSystemLoader
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from ddagent.product.cases import CaseRegistry
from ddagent.product.health import LAMPS, HealthRejected, read_health
from ddagent.product.metadata import clean_text
from ddagent.product.preprocess import MAX_IMAGE_BYTES

MAX_REQUEST = 2 * MAX_IMAGE_BYTES + 32768
COOKIE = "ddagent_case_pair"
PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
                  "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"}


class _LimitedForm(MultiPartParser):
    """Apply the per-image limit while the parser is still streaming to disk."""

    file_limits: dict[str, int] | None = None

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self.part_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.part_bytes += end - start
        limit = (self.file_limits or {}).get(self._current_part.field_name, MAX_IMAGE_BYTES)
        if self.part_bytes > limit:
            raise _UploadLimit("单个文件超过上传上限")
        super().on_part_data(data, start, end)


class _UploadLimit(MultiPartException):
    pass


@dataclass
class _Pair:
    cookie: str
    expires: float
    approved: bool = False


def loopback_origin(request: Request) -> str | None:
    if not request.client or request.client.host != "127.0.0.1" or request.scope["scheme"] != "http":
        return None
    headers = request.headers
    if any(k == "forwarded" or k == "via" or k.startswith(("x-forwarded-", "cf-")) for k in headers):
        return None
    server = request.scope.get("server")
    if not server or server[0] != "127.0.0.1":
        return None
    host = "127.0.0.1" + (f":{server[1]}" if server[1] not in (80, None) else "")
    if headers.getlist("host") != [host]:
        return None
    origin = "http://" + host
    if "origin" in headers and headers.getlist("origin") != [origin]:
        return None
    return origin


def _admin(request: Request, expected: bytes) -> bool:
    values = request.headers.getlist("authorization")
    return len(values) == 1 and hmac.compare_digest(values[0].encode(), b"Bearer " + expected)


def upload_routes(registry: CaseRegistry, admin_token: bytes) -> list[Route]:
    if len(admin_token) < 32:
        raise ValueError("案例上传需要本机管理凭据")
    pairs: dict[str, _Pair] = {}
    template = Environment(autoescape=True, loader=FileSystemLoader(
        Path(__file__).parents[1] / "gateway/templates")).get_template("case_upload.html.j2")

    def error(message: str, status: int) -> Response:
        return JSONResponse({"error": message}, status_code=status, headers=PRIVATE_HEADERS)

    def expire() -> None:
        now = time.monotonic()
        for key in [key for key, value in pairs.items() if value.expires <= now]:
            del pairs[key]

    async def page(request: Request) -> Response:
        origin = loopback_origin(request)
        if not origin:
            return error("此入口仅限本机", 403)
        expire()
        if len(pairs) >= 64:
            return error("本机待登记页面过多，请稍后重试", 429)
        key = secrets.token_hex(8)
        pair = _Pair(secrets.token_urlsafe(32), time.monotonic() + 600)
        pairs[key] = pair
        # Chromium uses the form document's referrer policy to serialize the
        # Origin on POST. Keep the origin available for the exact same-origin check.
        response = HTMLResponse(template.render(pair=key, origin=origin),
                                headers={**PRIVATE_HEADERS, "Referrer-Policy": "strict-origin"})
        response.set_cookie(COOKIE, pair.cookie, path="/cases", httponly=True, samesite="strict", max_age=600)
        return response

    async def authorize(request: Request) -> Response:
        if not loopback_origin(request) or not _admin(request, admin_token):
            return error("需要本机管理授权", 403)
        expire()
        pair = pairs.get(request.path_params["pair"])
        if pair is None:
            return error("配对编号不存在或已过期", 404)
        pair.approved = True
        return JSONResponse({"approved": True}, headers=PRIVATE_HEADERS)

    async def create(request: Request) -> Response:
        origin = loopback_origin(request)
        if not origin:
            return error("此入口仅限本机", 403)
        expire()
        if not _admin(request, admin_token):
            if request.headers.getlist("origin") != [origin]:
                return error("上传须由本机登记页发起", 403)
            browser_cookie = request.cookies.get(COOKIE, "").encode()
            key = next((key for key, pair in pairs.items() if pair.approved and
                        hmac.compare_digest(pair.cookie.encode(), browser_cookie)), None)
            if key is None:
                return error("请在本机授权此登记页后重试", 403)
            del pairs[key]
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "multipart/form-data":
            return error("需提交两期影像表单", 415)
        try:
            if int(request.headers.get("content-length", "0")) > MAX_REQUEST:
                return error("上传内容过大", 413)
        except ValueError:
            return error("上传长度无效", 400)

        async def chunks():
            total = 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_REQUEST:
                    raise _UploadLimit("上传内容过大")
                yield chunk

        parser = _LimitedForm(request.headers, chunks(), max_files=2, max_fields=7, max_part_size=1024)
        try:
            form = await parser.parse()
            keys = {"pre", "post", "name", "source", "modality", "aligned"}
            if not keys <= set(form) <= keys | {"gsd", "pre_date", "post_date"} or len(form.multi_items()) != len(form):
                return error("请完整填写表单，每栏仅提交一次", 400)
            pre, post = form["pre"], form["post"]
            if not isinstance(pre, UploadFile) or not isinstance(post, UploadFile) or form["aligned"] != "yes":
                return error("请选择两份影像，并确认两期已配准", 400)
            gsd = float(form["gsd"]) if form.get("gsd") else None
            case = await anyio.to_thread.run_sync(partial(
                registry.create_files, pre.file, pre.filename, post.file, post.filename, name=form["name"],
                gsd=gsd, source=form["source"], modality=form["modality"], pre_date=form.get("pre_date"),
                post_date=form.get("post_date")))
            card = await anyio.to_thread.run_sync(read_health, case)
        except HealthRejected as exc:
            if "text/html" in request.headers.get("accept", ""):
                return HTMLResponse(template.render(card=exc.card, lamps=LAMPS, name=clean_text(form["name"], 100)), status_code=422,
                                    headers=PRIVATE_HEADERS)
            return JSONResponse({"error": "红灯 · 拒绝登记", "health": exc.card}, status_code=422, headers=PRIVATE_HEADERS)
        except _UploadLimit:
            return error("上传内容过大", 413)
        except (MultiPartException, ClientDisconnect, ValueError, TypeError):
            return error("未完成。请核对影像格式、尺寸、配准、GSD 和表单内容。", 400)
        except (OSError, KeyError):
            return error("未完成。案例资源或登记写入失败。", 503)
        finally:
            # Also close spooled files on disconnect or malformed multipart,
            # including errors which Starlette does not classify as MultiPartException.
            for stream in parser._files_to_close_on_error:
                stream.close()
        if "text/html" in request.headers.get("accept", ""):
            return HTMLResponse(template.render(case=case, card=card, lamps=LAMPS), status_code=201, headers=PRIVATE_HEADERS)
        return JSONResponse({"case_id": case.case_id, "manifest_sha256": case.manifest_sha256},
                            status_code=201, headers=PRIVATE_HEADERS)

    return [Route("/cases/new", page, methods=["GET"]), Route("/cases", create, methods=["POST"]),
            Route("/cases/pair/{pair}", authorize, methods=["POST"])]


def authorize_browser(url: str, pair: str, token: str, *, review: bool = False, workbench: bool = False) -> bool:
    """The public pairing ID can be typed in a shell. Admin credentials stay in env."""
    import re

    import httpx

    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment or not re.fullmatch("[0-9a-f]{16}", pair)):
        raise ValueError("本机配对地址或编号无效")
    if len(token.encode()) < 32:
        raise ValueError("请在受保护的本机环境中配置管理凭据")
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=10) as client:
            prefix = "/workbench/pair/" if workbench else "/reviews/pair/" if review else "/cases/pair/"
            result = client.post(url.rstrip("/") + prefix + pair, headers={"Authorization": "Bearer " + token})
            return result.status_code == 200 and result.json().get("approved") is True
    except httpx.HTTPError:
        return False
