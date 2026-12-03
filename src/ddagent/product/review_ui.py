"""Local browser pairing and per-feature review on the signed case report."""

import hmac
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from ddagent.data.io import json_bytes
from ddagent.gateway.evidence import signed_url
from ddagent.hashing import sha256_bytes
from ddagent.ops.redact import redact
from ddagent.product.brand import PRODUCT_NAME
from ddagent.product.confidence import confidence_band
from ddagent.product.report import TEMPLATE, _bound_file
from ddagent.product.review import DECISIONS, LEVEL_NAMES, Conflict, append_review
from ddagent.product.upload import _admin, loopback_origin
from ddagent.product.workbench import embed_headers, owns_report

COOKIE = "ddagent_region_pair"
TEMPLATE_REVIEW = TEMPLATE.environment.get_template("region_review.html.j2")
HEADERS = {
    "Cache-Control": "no-store",
    # Chromium uses the referrer policy for Origin on ordinary form navigation.
    # Send just the origin; the signed report path must never enter the referrer.
    "Referrer-Policy": "strict-origin",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}


@dataclass
class Pair:
    session: str
    cookie: str
    csrf: str
    until: float
    approved: bool = False
    workbench: bool = False


class PairingRequired(PermissionError):
    """The submitting browser has no valid paired form for this session."""


class ReviewBrowser:
    def __init__(self, admin: bytes):
        self.admin = admin
        self.pairs: dict[str, Pair] = {}
        self.lock = threading.RLock()

    def expire(self):
        now = time.monotonic()
        self.pairs = {k: pair for k, pair in self.pairs.items() if pair.until > now}

    async def approve(self, request):
        if not loopback_origin(request) or not _admin(request, self.admin):
            return Response(status_code=403, headers=HEADERS)
        with self.lock:
            self.expire()
            pair = self.pairs.get(request.path_params["pair"])
            if not pair:
                return Response(status_code=404, headers=HEADERS)
            pair.approved = True
        return JSONResponse({"approved": True}, headers=HEADERS)

    def find(self, request, token, *, create=False):
        with self.lock:
            self.expire()
            cookie = request.cookies.get(COOKIE, "").encode()
            workbench = owns_report(request, token)
            for key, pair in self.pairs.items():
                if pair.session == token and hmac.compare_digest(pair.cookie.encode(), cookie):
                    if pair.workbench and not workbench:
                        continue
                    if workbench and not pair.approved:
                        pair.approved, pair.workbench = True, True
                    return key, pair
            if not create or len(self.pairs) >= 128:
                return None, None
            key = secrets.token_hex(8)
            pair = Pair(token, secrets.token_urlsafe(32), secrets.token_hex(32), time.monotonic() + 1800,
                        approved=workbench, workbench=workbench)
            self.pairs[key] = pair
            return key, pair

    def page(self, request, config, store, session, report, inventory, state, latest, scores=None, missed=None):
        token = session.session
        prefix = f"/reports/{token}"
        exp = int(request.query_params["exp"])
        review_url = signed_url(config, prefix + "/review", exp)
        context = dict(
            report=report,
            product_name=PRODUCT_NAME,
            report_url=signed_url(config, prefix, exp),
            review_url=review_url,
            origin=loopback_origin(request),
            names=LEVEL_NAMES,
            decisions=DECISIONS,
            scores=scores,
            band=confidence_band,
        )
        key, pair = self.find(request, token, create=True)
        if not pair:
            return Response(status_code=429, headers=HEADERS)
        if not pair.approved:
            response = HTMLResponse(TEMPLATE_REVIEW.render(**context, pair_key=key), headers=HEADERS)
            response.set_cookie(
                COOKIE, pair.cookie, path=prefix + "/", max_age=1800, httponly=True, samesite="strict"
            )
            return response
        scope = request.query_params.get("list", "all" if scores is not None else "damaged")
        if scope not in {"damaged", "all"}:
            raise ValueError("invalid filter")
        regions = inventory.ordered(scope, scores)
        default_key = next((r["key"] for r in regions if r["key"] not in latest), regions[0]["key"] if regions else "")
        selected = request.query_params.get("region", default_key)
        if selected and selected not in {r["key"] for r in regions}:
            raise ValueError("region outside the selected list")
        region = inventory.regions.get(selected)
        candidates = missed or []
        candidate = None
        if "candidate" in request.query_params:
            candidate = next((r for r in candidates if r["key"] == request.query_params["candidate"]), None)
            if candidate is None:
                raise ValueError("unknown candidate")
            region = None
        viewed = candidate or region
        images = {}
        minimap = None
        if viewed:
            for entry in store.inputs[token]:
                if entry.role in ("pre_image", "post_image") and entry.sha256 == report["inputs"][entry.role]:
                    source = _bound_file(store.paths.data_public, entry.abs_path, entry.sha256)
                    images[entry.role] = inventory.preview(viewed, source)
                    if entry.role == "post_image":
                        minimap = inventory.minimap(viewed, source)
            if len(images) != 2:
                raise ValueError("paired inputs missing")
        nonce = secrets.token_urlsafe(18)
        headers = embed_headers(request, token, HEADERS)
        headers = {**headers, "Content-Security-Policy": headers["Content-Security-Policy"] + f"; script-src 'nonce-{nonce}'"}
        response = HTMLResponse(
            TEMPLATE_REVIEW.render(
                **context,
                pair_key=None,
                scope=scope,
                regions=regions,
                region=region,
                candidate=candidate, candidates=candidates, minimap=minimap, nonce=nonce,
                graded=sum(r["key"] in latest and latest[r["key"]]["decision"] != "unknown" for r in regions),
                images=images,
                latest=latest,
                state=state,
                csrf=pair.csrf,
                source=sha256_bytes(json_bytes(inventory.sources)),
                request_id=secrets.token_hex(16),
            ),
            headers=headers,
        )
        if not hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), pair.cookie.encode()):
            response.set_cookie(COOKIE, pair.cookie, path=prefix + "/", max_age=1800, httponly=True, samesite="strict")
        return response

    async def form(self, request, session):
        origin = loopback_origin(request)
        _, pair = self.find(request, session.session)
        if not origin or not pair or not pair.approved or request.headers.getlist("origin") != [origin]:
            raise PairingRequired
        if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
            raise ValueError("expected review form")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 12288:
                raise ValueError("review form too large")
            raw.extend(chunk)
        pairs = parse_qsl(
            raw.decode("ascii"),
            keep_blank_values=True,
            errors="strict",
            strict_parsing=True,
            max_num_fields=10,
        )
        fields = dict(pairs)
        if len(fields) != len(pairs) or not hmac.compare_digest(
            fields.pop("csrf", "").encode(), pair.csrf.encode()
        ):
            raise PairingRequired
        private = (session.session, pair.csrf, pair.cookie)
        for name in ("note", "reviewer"):
            if name in fields and redact(fields[name], secrets=private) != fields[name]:
                raise ValueError("private values cannot be saved in a review")
        return fields

    def save(self, fields, folder, inventory, config, request, session, scores=None):
        scope = request.query_params.get("list", "damaged")
        if scope not in {"damaged", "all"}:
            raise ValueError("invalid filter")
        try:
            append_review(folder, inventory, fields)
        except Conflict:
            return JSONResponse(
                {"error": "复核版本已更新，请刷新并核对后再提交。"}, status_code=409, headers=HEADERS
            )
        url = signed_url(config, f"/reports/{session.session}/review", int(request.query_params["exp"]))
        if inventory.regions[fields["region"]]["level"] == 1:
            scope = "all"
        next_key = fields["region"]
        if request.query_params.get("advance") == "1":
            from ddagent.product.review import snapshot

            _, _, latest = snapshot(folder, inventory)
            ordered = [r["key"] for r in inventory.ordered(scope, scores)]
            i = ordered.index(next_key)
            next_key = next((k for k in ordered[i+1:] + ordered[:i] if k not in latest), next_key)
        return RedirectResponse(
            url + "&list=" + scope + "&region=" + next_key, status_code=303, headers=HEADERS
        )
