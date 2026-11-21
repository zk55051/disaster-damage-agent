"""Error codes and guard events; 02 §7 is the sole code inventory."""

from dataclasses import dataclass
from typing import Any, Literal

from ddagent.schemas.common import Check, ErrorCode, Record, Source


class ErrorObject(Record):
    code: ErrorCode
    message: str
    retryable: bool
    source: Source
    subcode: str | None = None


class GuardEvent(Record):
    guard: Literal["scope", "pre", "post", "answer"]
    check: Check
    code: ErrorCode
    action: Literal["reject", "rewrite", "warn", "info"]
    enforced: bool
    source: Source
    message: str
    detail: dict[str, Any]


@dataclass(frozen=True)
class ErrorSpec:
    name: str
    # None preserves '—' / conditional defaults instead of inventing a bool.
    default_retryable: bool | None
    default_source: Source | None
    sources: tuple[Source, ...]


ERROR_CODES: dict[str, ErrorSpec] = {
    "E-01": ErrorSpec("工具不存在、不在白名单或 Schema 不符", True, "model", ("model",)),
    "E-02": ErrorSpec("classes 为空、越界或与上游 class_schema 不符", True, "model", ("model",)),
    "E-03": ErrorSpec("GSD 被改写为绑定值（信息）", None, "model", ("model",)),
    "E-04": ErrorSpec("无 GSD 来源，或像素/世界坐标框架混用", None, None, ("data", "model")),
    "E-05": ErrorSpec("session 或句柄不存在、跨作用域、原始路径或产物类型不符", True, "model", ("model",)),
    "E-06": ErrorSpec("工具返回 stub 或 error", False, "tool", ("tool",)),
    "E-07": ErrorSpec("有效空结果（信息）", None, "tool", ("tool",)),
    "E-08": ErrorSpec("非致命告警", None, "tool", ("tool",)),
    "E-09": ErrorSpec("幂等命中（信息）", None, "platform", ("platform",)),
    "E-10": ErrorSpec("工具服务崩溃或无响应", False, "platform", ("platform",)),
    "E-11": ErrorSpec("单步或会话超时，或会话已提交/已关闭", False, "platform", ("platform",)),
    "E-12": ErrorSpec("答案数值缺证据、证据无效或与证据值不一致", True, "model", ("model",)),
    "E-13": ErrorSpec("模态不匹配、灾前/灾后尺寸不一致或角色错误", True, None, ("model", "data")),
    "E-14": ErrorSpec("空结果信封（缺输入却返回 0、且不带 stub）", False, "data", ("data",)),
    "E-15": ErrorSpec("数值前提违规（分母为 0、距离 ≤0）", True, "model", ("model",)),
    "E-16": ErrorSpec("产物缺失、过旧、越界、尺寸/dtype/值域不符或无法读取", False, "tool", ("tool",)),
    "E-17": ErrorSpec("必要步骤链缺失", True, "model", ("model",)),
}


def make_error(code: str, message: str, **kw: Any) -> ErrorObject:
    """Fill only unconditional defaults; callers choose scenario-specific values.

    E-04 requires explicit retryable and source (no GSD vs frame mixing).
    E-13 requires source. Information codes normally belong in GuardEvent; if
    represented as ErrorObject, its required bool must be chosen explicitly.
    """
    if code not in ERROR_CODES:
        raise ValueError(f"unknown error code: {code}")
    spec = ERROR_CODES[code]
    fields = dict(kw)
    for key, default in (("retryable", spec.default_retryable), ("source", spec.default_source)):
        if key not in fields:
            if default is None:
                raise ValueError(f"{code} requires explicit {key}; 02 §7 has no single default")
            fields[key] = default
    if fields["source"] not in spec.sources:
        raise ValueError(f"{code} source must be one of {spec.sources}")
    return ErrorObject(code=code, message=message, **fields)
