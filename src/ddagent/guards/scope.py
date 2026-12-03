"""S0 pure scope checks; executor supplies filesystem identity failures."""

import re
import unicodedata
from typing import TYPE_CHECKING

from ddagent.guards.events import guard_event
from ddagent.ids import looks_like_raw_path
from ddagent.schemas.errors import GuardEvent
from ddagent.schemas.tool_contracts import INPUT_KINDS

if TYPE_CHECKING:
    from ddagent.guards.pre import PreContext


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


_SUMMARY_PATH = re.compile(
    r"\.\.[/\\]|\\|[A-Za-z]:/|[A-Za-z][A-Za-z0-9+.-]*://|"
    r"(?:^|[\s:：,，;；(（='\"「])/(?!\s)|/(?:etc|usr|var|root|home|tmp|proc|sys|dev)(?:/|$)",
    re.IGNORECASE,
)


def check_S0(ctx: "PreContext") -> list[GuardEvent]:
    available = sorted([r.handle for r in ctx.registry.inputs] + list(ctx.registry.artifacts))
    hint = {"available_handles": available}
    if ctx.tool:
        for name in ctx.tool.param_order:
            if ctx.tool.params[name].kind not in INPUT_KINDS or name not in ctx.args:
                continue
            value = ctx.args[name]
            if value is None and not ctx.tool.params[name].required:
                continue
            internal_raw = ctx.allow_raw_paths and isinstance(value, str) and looks_like_raw_path(value)
            if name not in ctx.records and not internal_raw:
                return [guard_event("S0", "E-05", "reject",
                    "file arguments require a handle from this session; available: " + ", ".join(available),
                    detail={"arg": name, "hint": hint})]
    # P1 has validated these exact scalar parameter positions. Nested records
    # and every other string still pass through the original S0 path check.
    scanned = {name: value for name, value in ctx.args.items() if not (
        ctx.tool and name in ctx.tool.params and ctx.tool.params[name].kind in {"field_path", "label_template"})}
    summary_path = False
    answer = scanned.get("answer")
    if ctx.product_submission and isinstance(answer, dict) and isinstance(answer.get("model_summary"), str):
        answer = dict(answer)
        summary = unicodedata.normalize("NFKC", answer.pop("model_summary"))
        summary_path = bool(_SUMMARY_PATH.search(summary.strip()))
        scanned["answer"] = answer
    if not ctx.allow_raw_paths and (summary_path or any(looks_like_raw_path(value) for value in strings(scanned))):
        return [guard_event("S0", "E-05", "reject", "raw paths and URLs are not allowed; use session handles",
                            detail={"hint": hint})]
    if ctx.scope_errors:
        name = sorted(ctx.scope_errors)[0]
        return [guard_event("S0", "E-05", "reject", ctx.scope_errors[name],
                            detail={"arg": name, "hint": hint})]
    return []
