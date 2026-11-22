"""The same single-user prompt for all groups; runtime templates are read only."""

import json
import re
from pathlib import Path

from ddagent.agent.dora_compat import answer_fields_hint
from ddagent.hashing import canonical_json, sha256_bytes, sha256_text

RUNTIME = Path(__file__).resolve().parents[3] / "prompts/runtime"
_PLACEHOLDERS = re.compile(r"\{\{(SESSION|RULES_BLOCK|QUESTION|CONTEXT|ANSWER_FIELDS)\}\}")


def _trim_blank_lines(value: str) -> str:
    lines = value.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def render_literal(template: str, values: dict[str, str]) -> str:
    """Substitute known tokens in one scan; inserted user text stays literal."""
    values = {key: _trim_blank_lines(value) for key, value in values.items()}
    return _PLACEHOLDERS.sub(lambda match: values[match[1]], template).rstrip("\r\n") + "\n"


def render_user_message(context: dict, session: str, *, template_dir: Path = RUNTIME) -> str:
    values = {
        "SESSION": session,
        "RULES_BLOCK": (template_dir / "rules_block.md").read_text(encoding="utf-8"),
        "QUESTION": context["question"],
        "CONTEXT": "Sample Metadata:\n" + json.dumps(context["metadata"], indent=2, ensure_ascii=False),
        "ANSWER_FIELDS": answer_fields_hint(context["answer_fields"], context.get("answer_format")),
    }
    template = (template_dir / "agent_user_template.md").read_text(encoding="utf-8")
    # Scan the template once; inserted text cannot introduce substitutions.
    return render_literal(template, values)


def prompt_templates_sha256(*, template_dir: Path = RUNTIME) -> str:
    hashes = {name: sha256_bytes((template_dir / name).read_bytes())
              for name in ("agent_user_template.md", "rules_block.md")}
    return sha256_text(canonical_json(hashes))


def rendered_sha256(text: str) -> str:
    return sha256_text(text)
