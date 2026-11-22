"""DORA prompt compatibility helpers, without importing its runner or gold data.

Copied from DORA 0463254, dora/agent/prompts.py L39–52, L81–103,
Apache-2.0. Type annotations modernized only; behavior is unchanged.
"""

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
