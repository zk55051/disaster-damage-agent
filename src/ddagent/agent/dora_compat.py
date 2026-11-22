"""DORA prompt compatibility helpers, without importing its runner or gold data.

Copied from DORA 0463254, dora/agent/prompts.py L39–52, L81–103,
Apache-2.0. Type annotations modernized only; behavior is unchanged.
"""

import json
from typing import Any

_TYPE_DISPLAY = {
    "scalar_count": "integer", "scalar_continuous": "float", "scalar_numeric": "float",
    "exact_match": "string", "scalar_dict": "dict {string: number}", "set_f1": "list of strings",
    "ranking_kendall": "list of strings (ranked)", "polygon_iou": "file path (GeoJSON)",
    "point_pixel": "integer (pixel coordinate)", "point_haversine": "float (decimal degrees)",
    "text_bleu": "string",
}


def answer_fields_hint(eval_spec: dict[str, str], answer_format: dict[str, str] | None = None) -> str:
    answer_format = answer_format or {}
    fields = []
    for field, field_type in (eval_spec or {}).items():
        if field_type == "ignore":
            continue
        if field_type == "ratio_pct":
            lower = field.lower()
            if lower.endswith(("_pct", "_percent", "_percentage")):
                dtype = "float in [0, 100] (e.g., 55.0 means 55%)"
            elif lower.endswith(("_ratio", "_share", "_fraction")):
                dtype = "float in [0, 1] (e.g., 0.55 means 55%)"
            else:
                dtype = "float (match the field-name suffix: _ratio=[0,1], _pct=[0,100])"
        else:
            dtype = _TYPE_DISPLAY.get(field_type, field_type)
        keys = answer_format.get(field)
        fields.append(f'  - "{field}": {dtype}' + (f"; {keys}" if keys else ""))
    if not fields:
        return ""
    return "ANSWER_FIELDS (your <Answer> must be a JSON object with exactly these keys):\n" + "\n".join(fields)


# DORA 0463254, dora/agent/prompts.py L62–64, Apache-2.0.
def to_model_tool_name(name: str) -> str:
    return name.replace(".", "_") if isinstance(name, str) else name


# DORA 0463254, dora/agent/runner.py L66–119, Apache-2.0.
# Kept independent of LangGraph, tool servers and benchmark data loaders.
def message_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                for key in ("text", "content", "value"):
                    if key in item:
                        parts.append(str(item[key]))
                        break
                else:
                    parts.append(json.dumps(item, ensure_ascii=False))
            else:
                parts.append(str(item))
        return "\n".join(p for p in parts if p)
    return str(content)


def _parse_json_object(text: str) -> dict | None:
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1] if "{" in text and "}" in text else None):
        if candidate:
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except (ValueError, TypeError):
                pass
    return None


def extract_answer(messages: list[Any]) -> dict | str:
    """Match DORA's latest tagged AI message, then latest nonempty AI fallback."""
    fallback = None
    for message in reversed(messages):
        if getattr(message, "type", None) != "ai":
            continue
        content = message_text(message.content)
        if "<Answer>" in content and "</Answer>" in content:
            answer = content[content.find("<Answer>") + len("<Answer>"): content.find("</Answer>")].strip()
            parsed = _parse_json_object(answer)
            return parsed if parsed is not None else answer
        if content.strip() and fallback is None:
            fallback = content
    if fallback is not None:
        parsed = _parse_json_object(fallback[fallback.find("{"): fallback.rfind("}") + 1]) if "{" in fallback and "}" in fallback else None
        return parsed if parsed is not None else fallback
    return "No answer found"
