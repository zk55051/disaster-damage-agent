"""Draft 2020-12 schemas match validation and reproduce byte-for-byte."""

import copy
import json
from datetime import datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from ddagent.hashing import canonical_json
from ddagent.schemas import export_schemas

ROOT = Path(__file__).resolve().parents[2]
NAMES = {
    "PublicTask", "InputRef", "Session", "InputRecord", "Artifact", "GuardEvent", "ErrorObject",
    "ToolCallRecord", "Observation", "SubmitRecord", "ReplayRecord", "EnvSnapshot", "RunIndexLine",
}
EXAMPLES = json.loads((ROOT / "tests/fixtures/contracts.json").read_text(encoding="utf-8"))
FORMATS = FormatChecker()


@FORMATS.checks("date-time", raises=ValueError)
def valid_datetime(value):
    # jsonschema's RFC3339 checker is optional and not installed in the light
    # environment. The schema's pattern enforces spelling; stdlib checks dates.
    if isinstance(value, str):
        return datetime.fromisoformat(value).tzinfo is not None
    return True


def test_export_reproducible_and_committed(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    a, b = export_schemas(first), export_schemas(second)
    expected = {f"{name}.schema.json" for name in NAMES}
    assert {p.name for p in a} == {p.name for p in b} == expected
    assert {p.name for p in first.iterdir()} == {p.name for p in second.iterdir()} == expected
    for name in expected:
        raw = (first / name).read_bytes()
        assert raw == (second / name).read_bytes() == (ROOT / "docs/schemas" / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
        assert raw.endswith(b"\n")
        schema = json.loads(raw.decode("utf-8"))
        assert raw.decode("utf-8") == canonical_json(schema) + "\n"
        model_name = name.removesuffix(".schema.json")
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["$id"] == f"ddagent/{model_name}/1.0"
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, format_checker=FORMATS)
        validator.validate(EXAMPLES[model_name])
        with pytest.raises(ValidationError):
            validator.validate({**EXAMPLES[model_name], "unexpected": 1})
        for definition in [schema, *schema.get("$defs", {}).values()]:
            if definition.get("type") == "object" and "properties" in definition:
                assert definition["additionalProperties"] is False
    before = {p.name: p.read_bytes() for p in first.iterdir()}
    export_schemas(first)
    assert before == {p.name: p.read_bytes() for p in first.iterdir()}


@pytest.mark.parametrize(("name", "path", "value"), [
    ("Session", ("created_at",), "2026-02-30T00:00:00Z"),
    ("Session", ("created_at",), "2026-11-26T00:00:00+00:00"),
    ("Session", ("created_at",), "2026-11-26T00:00:00Z\n"),
    ("Session", ("run_id",), "run\n"), ("Session", ("next_step",), True),
    ("Artifact", ("sha256",), "A" * 64), ("Artifact", ("sha256",), "a" * 64 + "\n"),
    ("Artifact", ("handle",), "@s1.polygons.0"), ("Artifact", ("producer", "unexpected"), 1),
    ("ToolCallRecord", ("metrics", "unexpected"), 1),
    ("InputRecord", ("file", "transform"), [1, 2, 3]),
    ("SubmitRecord", ("rewritten", "synthetic_area_m2", "from_"), 1),
])
def test_export_validation_rejects_bad_values(tmp_path, name, path, value):
    export_schemas(tmp_path)
    schema = json.loads((tmp_path / f"{name}.schema.json").read_text(encoding="utf-8"))
    payload = copy.deepcopy(EXAMPLES[name])
    node = payload
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(ValidationError):
        Draft202012Validator(schema, format_checker=FORMATS).validate(payload)
