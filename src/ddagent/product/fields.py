"""Stable submission envelope for case reports, independent of benchmark tasks."""

import math

REPORT_FIELDS = {f"level_{level}_{name}": kind for level in (1, 2, 3)
                 for name, kind in (("count", "scalar_count"), ("area_m2", "scalar_continuous"))}
REPORT_FIELDS["total_damaged_area_m2"] = "scalar_continuous"


def model_reply_status(text: str) -> str | None:
    if text.startswith("不支持"):
        return "unsupported"
    if text.startswith(("请提供", "请明确", "请补充", "请问", "请确认")):
        return "clarification"
    return None


def display_number(value: int | float) -> str:
    """Keep integer counts exact and suppress binary roundoff in displayed areas."""
    return str(value) if isinstance(value, int) else format(value, ".15g")


def valid_submission(answer: dict, evidence: dict) -> bool:
    if not isinstance(answer, dict) or not isinstance(evidence, dict):
        return False
    allowed = {*REPORT_FIELDS, "truck_trips_count", "model_summary"}
    if not REPORT_FIELDS.keys() <= answer.keys() <= allowed or evidence.keys() - (answer.keys() - {"model_summary"}):
        return False
    for field, value in answer.items():
        if value is None:
            continue
        if field == "model_summary":
            if not isinstance(value, str) or len(value) > 4096:
                return False
        elif field.endswith("_count"):
            if type(value) is not int or value < 0:
                return False
        elif type(value) not in (int, float) or value < 0 or (type(value) is float and not math.isfinite(value)):
            return False
    return all(isinstance(ref, str) for ref in evidence.values())
