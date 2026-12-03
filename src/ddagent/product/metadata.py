"""Bound untrusted case descriptions before encoding them for a model."""

import unicodedata

from ddagent.hashing import canonical_json


def clean_text(value: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError("案例文字必须为文本")
    value = "".join(" " if not char.isprintable() or unicodedata.category(char).startswith("C")
                    else char for char in value)
    value = " ".join(value.split())[:limit].strip()
    if not value:
        raise ValueError("案例名称或来源不能为空")
    return value


def case_data_block(data: dict) -> str:
    # JSON escapes string delimiters; also escape markup so values cannot close the enclosing tag.
    encoded = canonical_json(data).replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    return "<case_data>" + encoded + "</case_data>"
