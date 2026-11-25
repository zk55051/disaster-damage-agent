"""Verified-origin HTTPS readiness probe; no admin capability is used.

API signatures checked against installed httpx 0.28.1, MCP 1.27.0
client/session.py and client/streamable_http.py. Supplying our own HTTP client
is essential: the SDK's default client enables redirects.
"""

import hashlib
import math
import socket
import ssl
from datetime import timedelta
from functools import partial
from urllib.parse import urlsplit

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ddagent.ledger import store as disk
from ddagent.timeutil import utc_now_iso


def origin(value: str) -> tuple[str, str, int]:
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.path not in ("", "/") or url.query or url.fragment or "\\" in value
            or any(ord(c) < 33 for c in value)):
        raise ValueError("probe requires a credential-free HTTPS origin")
    host = url.hostname.encode("idna").decode("ascii").lower()
    port = 443 if url.port is None else url.port
    if port < 1 or url.netloc.endswith(":"):
        raise ValueError("invalid HTTPS port")
    return "https", host, port


def tls_probe(host: str, port: int, context: ssl.SSLContext, timeout_s: float) -> dict:
    """One verified handshake, retaining diagnostics from THAT socket on failure.

Python 3.11 exposes leaf certificates publicly, but only some OpenSSL builds
expose received chains on the private SSL object. The optional diagnostic read
never creates an unverified connection. Missing chain data is explicit.
"""
    result = {"ok": False, "verification": "system_default_ca", "chain": [],
              "chain_available": False}
    stream = None
    try:
        with socket.create_connection((host, port), timeout=timeout_s) as raw:
            stream = context.wrap_socket(raw, server_hostname=host, do_handshake_on_connect=False)
            with stream:
                try:
                    stream.do_handshake()
                    leaf = stream.getpeercert()
                    result.update(ok=True, peer=leaf, protocol=stream.version())
                except ssl.SSLCertVerificationError as exc:
                    result.update(error_type=type(exc).__name__, verify_code=exc.verify_code,
                                  verify_message=exc.verify_message)
                finally:
                    # Capability-check only: Python/OpenSSL versions differ.
                    reader = getattr(getattr(stream, "_sslobj", None), "get_unverified_chain", None)
                    if reader:
                        try:
                            certificates = reader() or []
                            result["chain"] = [hashlib.sha256(c.public_bytes().encode("ascii")).hexdigest()
                                               for c in certificates]
                            result["chain_available"] = bool(certificates)
                        except (ValueError, OSError, AttributeError, TypeError):
                            pass
    except Exception as exc:
        result["error_type"] = type(exc).__name__
    if not result["chain_available"]:
        result["chain_note"] = "chain unavailable from the verified handshake; no unverified retry performed"
    return result


async def mcp_probe(http: httpx.AsyncClient, url: str, timeout_s: float) -> dict:
    async with streamable_http_client(url, http_client=http) as (rx, tx, _):
        async with ClientSession(rx, tx, read_timeout_seconds=timedelta(seconds=timeout_s)) as session:
            initialized = await session.initialize()
            names, cursors, cursor = [], set(), None
            for _ in range(16):
                response = await session.list_tools(cursor=cursor)
                names.extend(tool.name for tool in response.tools)
                cursor = response.nextCursor
                if not cursor:
                    return {"initialized": True, "protocol_version": initialized.protocolVersion, "tools": names}
                if cursor in cursors:
                    raise ValueError("repeated MCP pagination cursor")
                cursors.add(cursor)
            raise ValueError("MCP tool pagination limit exceeded")


async def check_public(url: str, *, expected_url: str, agent_token: str, expected_tools: list[str],
                       output, timeout_s: float = 30, tls_checker=tls_probe, transport=None,
                       mcp_checker=mcp_probe, admin_status: int = 404, get_stream: bool = False) -> dict:
    """TLS/MCP seams are injectable for offline tests; CLI has no bypass option."""
    result = {"at": utc_now_iso(), "ok": False, "checks": {}}
    checks = result["checks"]
    try:
        target = origin(url)
        if target != origin(expected_url):
            raise ValueError("probe origin differs from configured public origin")
        if (not math.isfinite(timeout_s) or timeout_s <= 0 or len(agent_token.encode()) < 32
                or not expected_tools or len(expected_tools) != len(set(expected_tools)) or admin_status not in (403, 404)):
            raise ValueError("missing probe credential or whitelist")
        scheme, host, port = target
        host_part = f"[{host}]" if ":" in host else host
        base = f"{scheme}://{host_part}" + (f":{port}" if port != 443 else "")
        result["origin"] = base
        context = ssl.create_default_context()  # system trust, hostname verification, CERT_REQUIRED
        checks["tls"] = await anyio.to_thread.run_sync(partial(tls_checker, host, port, context, timeout_s))
        if checks["tls"].get("ok") is not True:
            for name in ("health", "mcp", "mcp_get_stream", "unauthenticated_mcp", "admin"):
                checks[name] = {"ok": False, "skipped": "tls_failed"}
        else:
            async def bound_request(request):
                # No redirection (including same-origin) and no ambient auth,
                # cookies or proxy configuration. Gate every MCP SDK request.
                parsed = request.url
                if (parsed.scheme, parsed.host.lower(), 443 if parsed.port is None else parsed.port) != target:
                    raise ValueError("request escaped configured origin")
                request.headers.pop("Cookie", None)
                if parsed.path == "/mcp" and not request.extensions.get("ddagent_no_auth"):
                    request.headers["Authorization"] = "Bearer " + agent_token
                else:
                    request.headers.pop("Authorization", None)

            async with httpx.AsyncClient(verify=context, trust_env=False, follow_redirects=False,
                    timeout=timeout_s, transport=transport, event_hooks={"request": [bound_request]}) as http:
                try:
                    response = await http.get(base + "/healthz")
                    body = response.json() if response.status_code == 200 else None
                    checks["health"] = {"ok": response.status_code == 200 and isinstance(body, dict)
                                        and body.get("ok") is True, "http_status": response.status_code}
                except Exception as exc:
                    checks["health"] = {"ok": False, "error_type": type(exc).__name__}
                try:
                    with anyio.fail_after(timeout_s):
                        mcp = await mcp_checker(http, base + "/mcp", timeout_s)
                    actual = mcp.get("tools", [])
                    checks["mcp"] = {"ok": mcp.get("initialized") is True and len(actual) == len(expected_tools)
                                      and set(actual) == set(expected_tools),
                                      "initialized": mcp.get("initialized") is True,
                                      "missing": sorted(set(expected_tools) - set(actual)),
                                      "unexpected_count": len(set(actual) - set(expected_tools)),
                                      "tool_count": len(actual)}
                except Exception as exc:
                    checks["mcp"] = {"ok": False, "error_type": type(exc).__name__}
                if get_stream:
                    checks["mcp_get_stream"] = {"ok": True, "skipped": "get_stream_enabled"}
                else:
                    try:
                        # N04: authenticated GET must be refused (405) instead of
                        # holding an SSE stream open; read status only, never a body.
                        with anyio.fail_after(min(timeout_s, 10)):
                            async with http.stream("GET", base + "/mcp",
                                                   headers={"Accept": "text/event-stream"}) as response:
                                status, allow = response.status_code, response.headers.get("allow")
                        checks["mcp_get_stream"] = {"ok": status == 405 and bool(allow and allow.strip()), "http_status": status,
                                                    "expected_status": 405, "allow": allow}
                    except Exception as exc:
                        checks["mcp_get_stream"] = {"ok": False, "error_type": type(exc).__name__}
                try:
                    response = await http.post(base + "/mcp", extensions={"ddagent_no_auth": True},
                        headers={"Accept": "application/json, text/event-stream"}, json={
                            "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                                "protocolVersion": "2025-11-25", "capabilities": {},
                                "clientInfo": {"name": "ddagent-public-probe", "version": "1.0"}}})
                    checks["unauthenticated_mcp"] = {"ok": response.status_code == 401,
                        "http_status": response.status_code, "credentials_sent": False}
                except Exception as exc:
                    checks["unauthenticated_mcp"] = {"ok": False, "error_type": type(exc).__name__}
                try:
                    # Credentialless probe: the reverse proxy must deny the
                    # path before forwarding to the application's auth layer.
                    response = await http.get(base + "/admin/sessions")
                    checks["admin"] = {"ok": response.status_code == admin_status, "http_status": response.status_code,
                                       "expected_status": admin_status, "credentials_sent": False}
                except Exception as exc:
                    checks["admin"] = {"ok": False, "error_type": type(exc).__name__}
            result["ok"] = all(check.get("ok") is True for check in checks.values())
    except Exception as exc:
        result["error_type"] = type(exc).__name__
    # Do not preserve server-controlled bodies, names, exception messages,
    # Location headers, request headers or initialize server metadata.
    from ddagent.ops.redact import redact
    def clean(value):
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(item) for item in value]
        return redact(value, secrets=(agent_token,)) if isinstance(value, str) else value
    result = clean(result)
    output.parent.mkdir(parents=True, exist_ok=True)
    disk.write_json(output, result)
    return result
