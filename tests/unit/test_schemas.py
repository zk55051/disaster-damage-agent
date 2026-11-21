"""Contract examples, rejection boundaries and JSONL wire names (02)."""

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from ddagent.hashing import canonical_json
from ddagent.schemas import TOP_LEVEL_MODELS, Observation, SubmitRecord, to_json_line
from ddagent.schemas.errors import ERROR_CODES, make_error

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = json.loads((ROOT / "tests/fixtures/contracts.json").read_text(encoding="utf-8"))
MODELS = {model.__name__: model for model in TOP_LEVEL_MODELS}
NAMES = {
    "PublicTask", "InputRef", "Session", "InputRecord", "Artifact", "GuardEvent", "ErrorObject",
    "ToolCallRecord", "Observation", "SubmitRecord", "ReplayRecord", "EnvSnapshot", "RunIndexLine",
}


def test_fixture_generator_reproduces_committed_data(tmp_path):
    script = tmp_path / "make_fixtures.py"
    script.write_bytes((ROOT / "tests/fixtures/make_fixtures.py").read_bytes())
    subprocess.run([sys.executable, str(script)], cwd=tmp_path, check=True, timeout=30)
    assert (tmp_path / "contracts.json").read_bytes() == (ROOT / "tests/fixtures/contracts.json").read_bytes()
    generated = [p for p in tmp_path.rglob("*") if p.is_file() and p != script]
    assert len(list((tmp_path / "rasters").glob("*"))) == 10
    for path in generated:
        assert path.stat().st_size < 200_000
        assert path.read_bytes() == (ROOT / "tests/fixtures" / path.relative_to(tmp_path)).read_bytes()


@pytest.mark.parametrize(("name", "fields"), [
    ("InputRef", "keypath rel_path role"),
    ("PublicTask", "task_id sample_id event_id split task_category task_category_code question answer_fields answer_format metadata input_handles source_sha256"),
    ("Session", "session run_id task_id attempt_id group profile created_at deadline_at state state_history next_step answer_retries_left submitted_by public_task_sha256 client"),
    ("InputRecord", "handle role rel_path abs_path sha256 declared file frame"),
    ("Artifact", "handle key call_id output_key kind producer inputs path sha256 format size_bytes shape dtype value_set class_schema grid_source file_georeferenced frame gsd_m gsd_source feature_count valid_empty warnings cache created_at"),
    ("GuardEvent", "guard check code action enforced source message detail"),
    ("ErrorObject", "code message retryable source subcode"),
    ("ToolCallRecord", "call_id step_idx scope group profile tool_alias tool llm_raw_args resolved_args bindings status executed idempotent_of error guard_events shadow_events raw_output outputs observation metrics cache_key idempotency_key"),
    ("Observation", "status tool step result artifacts notes error hint"),
    ("SubmitRecord", "seq at submitted_by answer evidence verdict events shadow_events rewritten retries_left_after evidence_url"),
    ("ReplayRecord", "scope group profile client state close_reason public_task_sha256 calls final counts timing resources llm env replay_levels"),
    ("EnvSnapshot", "ddagent_git_commit ddagent_dirty dora_commit dora_inference_patch python platform torch cuda driver gpu_name checkpoints pip_freeze_sha256 gateway_config_sha256 contracts_sha256 whitelist_sha256 runtime_prompts_sha256 preregistration_sha256"),
    ("RunIndexLine", "run_id task_id attempt_id group client state wall_s n_calls n_rejected n_failed submitted_by verdict closed_at"),
])
def test_exact_protocol_field_inventory(name, fields):
    dumped = MODELS[name].model_validate(EXAMPLES[name]).model_dump(mode="json")
    assert set(dumped) == set(fields.split()) | {"schema_version"}


@pytest.mark.parametrize("name", sorted(NAMES))
def test_synthetic_contract_roundtrip(name):
    assert set(MODELS) == NAMES == set(EXAMPLES)
    model = MODELS[name].model_validate(EXAMPLES[name])
    dumped = model.model_dump(mode="json")
    assert dumped["schema_version"] == "1.0"
    assert MODELS[name].model_validate_json(to_json_line(model)) == model
    assert json.loads(to_json_line(model)) == dumped


@pytest.mark.parametrize("name", sorted(NAMES))
def test_extra_top_level_and_wrong_version_rejected(name):
    with pytest.raises(ValidationError, match="extra_forbidden"):
        MODELS[name].model_validate({**EXAMPLES[name], "unexpected": 1})
    with pytest.raises(ValidationError, match="literal_error"):
        MODELS[name].model_validate({**EXAMPLES[name], "schema_version": "2.0"})


def _at(payload, path):
    for key in path:
        payload = payload[key]
    return payload


# Explicit fixed nested structures, independent of the implementation classes.
NESTED = [
    ("PublicTask", ("input_handles", "@in.pre_image.image_path")),
    ("Session", ("state_history", 0)), ("InputRecord", ("declared",)), ("InputRecord", ("file",)),
    ("Artifact", ("producer",)), ("Artifact", ("inputs", 0)), ("Artifact", ("cache",)),
    ("Observation", ("artifacts", 0)), ("ToolCallRecord", ("scope",)),
    ("ToolCallRecord", ("guard_events", 0)), ("ToolCallRecord", ("metrics",)),
    ("SubmitRecord", ("rewritten", "synthetic_area_m2")),
    ("ReplayRecord", ("scope",)), ("ReplayRecord", ("final",)), ("ReplayRecord", ("counts",)),
    ("ReplayRecord", ("timing",)), ("ReplayRecord", ("resources",)), ("ReplayRecord", ("llm",)),
    ("ReplayRecord", ("env",)), ("ReplayRecord", ("replay_levels",)),
]


@pytest.mark.parametrize(("name", "path"), NESTED)
def test_nested_extra_fields_rejected(name, path):
    payload = copy.deepcopy(EXAMPLES[name])
    _at(payload, path)["unexpected"] = 1
    with pytest.raises(ValidationError, match="extra_forbidden"):
        MODELS[name].model_validate(payload)


def test_extra_binding_and_error_fields_rejected():
    payload = copy.deepcopy(EXAMPLES["ToolCallRecord"])
    payload["bindings"] = [{"arg": "pixel_size_m", "llm_value": 0.8, "bound_value": 0.3,
                            "source": "input_data.pre_image.pixel_size_m", "unexpected": 1}]
    with pytest.raises(ValidationError, match="extra_forbidden"):
        MODELS["ToolCallRecord"].model_validate(payload)
    obs = {"status": "failed", "tool": "synthetic", "step": 0,
           "error": {**EXAMPLES["ErrorObject"], "unexpected": 1}}
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Observation.model_validate(obs)


@pytest.mark.parametrize(("name", "path"), [
    ("PublicTask", ("metadata",)), ("GuardEvent", ("detail",)),
    ("ToolCallRecord", ("llm_raw_args",)), ("ToolCallRecord", ("resolved_args",)),
    ("ToolCallRecord", ("raw_output",)), ("ToolCallRecord", ("observation",)),
    ("Observation", ("result",)), ("SubmitRecord", ("answer",)), ("SubmitRecord", ("evidence",)),
])
def test_free_mappings_preserve_arbitrary_nested_json(name, path):
    payload = copy.deepcopy(EXAMPLES[name])
    _at(payload, path)["自由字段"] = {"nested": [1, False, None, {"x": "值"}]}
    dumped = MODELS[name].model_validate(payload).model_dump(mode="json")
    assert _at(dumped, path)["自由字段"] == _at(payload, path)["自由字段"]


def test_all_fenced_json_examples_from_02():
    spec = (ROOT / "docs/02_contracts.md").read_text(encoding="utf-8")
    examples = [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", spec, re.DOTALL)]
    assert len(examples) == 4
    for example in examples[:3]:
        model = Observation.model_validate(example)
        for key, value in example.items():
            if key == "error":
                assert model.error.code == value["code"]
                assert model.error.subcode == value.get("subcode")
            else:
                assert model.model_dump(mode="json")[key] == value
    # §6.1 is a tool request, not SubmitRecord. Its 's-…' is an explicitly
    # abbreviated token. Validate its answer/evidence unchanged in a receipt.
    submission = examples[3]
    assert set(submission) == {"session", "answer", "evidence"}
    receipt = SubmitRecord.model_validate({**EXAMPLES["SubmitRecord"],
                                          "answer": submission["answer"], "evidence": submission["evidence"]})
    assert receipt.answer == submission["answer"]
    assert receipt.evidence == submission["evidence"]


TIME_LOCATIONS = [
    ("Session", ("created_at",)), ("Session", ("deadline_at",)), ("Session", ("state_history", 0, "at")),
    ("InputRecord", ("declared", "timestamp")), ("Artifact", ("created_at",)),
    ("ToolCallRecord", ("metrics", "started_at")), ("ToolCallRecord", ("metrics", "ended_at")),
    ("SubmitRecord", ("at",)), ("ReplayRecord", ("timing", "created_at")),
    ("ReplayRecord", ("timing", "closed_at")), ("RunIndexLine", ("closed_at",)),
]


@pytest.mark.parametrize(("name", "path"), TIME_LOCATIONS)
@pytest.mark.parametrize("value", [
    "2026-11-26T10:00:00", "2026-11-26T10:00:00+00:00", "2026-11-26T10:00:00z",
    "2026-02-30T10:00:00Z", "2026-11-26T25:00:00Z", "not-a-dateZ", "2026-11-26Z",
    "2026-11-26 10:00:00Z", "2026-11-26T10:00:00Z\n",
])
def test_invalid_timestamps(name, path, value):
    payload = copy.deepcopy(EXAMPLES[name])
    _at(payload, path[:-1])[path[-1]] = value
    with pytest.raises(ValidationError):
        MODELS[name].model_validate(payload)


HASH_LOCATIONS = [
    ("PublicTask", ("source_sha256",)), ("Session", ("public_task_sha256",)),
    ("InputRecord", ("sha256",)), ("Artifact", ("sha256",)), ("Artifact", ("inputs", 0, "sha256")),
    ("Artifact", ("cache", "cache_key")), ("ToolCallRecord", ("cache_key",)),
    ("ToolCallRecord", ("idempotency_key",)), ("ReplayRecord", ("public_task_sha256",)),
    *[("EnvSnapshot", (field,)) for field in (
        "pip_freeze_sha256", "gateway_config_sha256", "contracts_sha256", "whitelist_sha256",
        "runtime_prompts_sha256", "preregistration_sha256",
    )],
    ("EnvSnapshot", ("checkpoints", "synthetic.safetensors")),
    ("ReplayRecord", ("llm", "prompt_sha256")),
]


@pytest.mark.parametrize(("name", "path"), HASH_LOCATIONS)
@pytest.mark.parametrize("value", ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n", ""])
def test_invalid_hashes(name, path, value):
    payload = copy.deepcopy(EXAMPLES[name])
    _at(payload, path[:-1])[path[-1]] = value
    with pytest.raises(ValidationError, match="string_pattern_mismatch"):
        MODELS[name].model_validate(payload)


@pytest.mark.parametrize(("name", "field", "value"), [
    ("PublicTask", "split", "train"), ("Session", "state", "created"), ("Session", "group", "G4"),
    ("Session", "profile", "strict"), ("Session", "client", "browser"), ("InputRef", "role", "image"),
    ("Artifact", "kind", "raster"), ("GuardEvent", "guard", "S0"), ("GuardEvent", "check", "P9"),
    ("GuardEvent", "action", "allow"), ("GuardEvent", "source", "user"), ("GuardEvent", "code", "E-18"),
    ("ToolCallRecord", "status", "REJECTED_BY_GUARD"), ("Observation", "status", "success"),
    ("SubmitRecord", "verdict", "unverified"), ("EnvSnapshot", "dora_inference_patch", "amp"),
])
def test_invalid_enums(name, field, value):
    with pytest.raises(ValidationError, match="literal_error"):
        MODELS[name].model_validate({**EXAMPLES[name], field: value})


def test_nullable_is_not_optional_and_counters_are_strict():
    session = dict(EXAMPLES["Session"])
    assert MODELS["Session"].model_validate(session).submitted_by is None
    del session["submitted_by"]
    with pytest.raises(ValidationError, match="missing"):
        MODELS["Session"].model_validate(session)
    for value in (True, "1", -1):
        with pytest.raises(ValidationError):
            MODELS["Session"].model_validate({**EXAMPLES["Session"], "next_step": value})
    for value in ("a" * 63, "A" * 64):
        with pytest.raises(ValidationError):
            MODELS["PublicTask"].model_validate({**EXAMPLES["PublicTask"], "source_sha256": value})


def test_partial_and_aborted_records():
    replay = copy.deepcopy(EXAMPLES["ReplayRecord"])
    replay.update(state="infra_aborted", final=None, llm={"model": "synthetic"})
    assert MODELS["ReplayRecord"].model_validate(replay).final is None
    artifact = copy.deepcopy(EXAMPLES["Artifact"])
    for key in ("shape", "dtype", "value_set"):
        del artifact[key]
    artifact.update(kind="vector", feature_count=0, valid_empty=True, class_schema=None, grid_source=None)
    assert MODELS["Artifact"].model_validate(artifact).shape is None
    submission = {**EXAMPLES["SubmitRecord"], "submitted_by": "fallback", "evidence": None}
    assert SubmitRecord.model_validate(submission).evidence is None


def test_error_table_complete_and_defaults():
    assert set(ERROR_CODES) == {f"E-{n:02d}" for n in range(1, 18)}
    expected = {
        "E-01": (True, "model"), "E-02": (True, "model"), "E-03": (None, "model"),
        "E-04": (None, None), "E-05": (True, "model"), "E-06": (False, "tool"),
        "E-07": (None, "tool"), "E-08": (None, "tool"), "E-09": (None, "platform"),
        "E-10": (False, "platform"), "E-11": (False, "platform"), "E-12": (True, "model"),
        "E-13": (True, None), "E-14": (False, "data"), "E-15": (True, "model"),
        "E-16": (False, "tool"), "E-17": (True, "model"),
    }
    for code, (retryable, source) in expected.items():
        spec = ERROR_CODES[code]
        assert spec.name
        assert (spec.default_retryable, spec.default_source) == (retryable, source)
        if retryable is not None and source is not None:
            error = make_error(code, "synthetic error")
            assert (error.code, error.retryable, error.source, error.subcode) == (code, retryable, source, None)
        else:
            with pytest.raises(ValueError, match="requires explicit"):
                make_error(code, "scenario required")


def test_conditional_errors_and_overrides():
    no_gsd = make_error("E-04", "no GSD", retryable=False, source="data")
    frame = make_error("E-04", "frame mismatch", retryable=True, source="model")
    assert not no_gsd.retryable and frame.retryable
    for code in ("E-03", "E-07", "E-08", "E-09"):
        assert make_error(code, "explicit bool", retryable=False).retryable is False
    assert make_error("E-13", "bad role", source="model").retryable
    assert make_error("E-13", "bad shape", source="data").source == "data"
    assert make_error("E-06", "out of memory", subcode="oom").subcode == "oom"
    assert make_error("E-02", "override", retryable=False).retryable is False
    with pytest.raises(ValueError, match="unknown error code"):
        make_error("E-18", "unknown")
    with pytest.raises(ValueError, match="source must be"):
        make_error("E-13", "wrong source", source="tool")
    with pytest.raises(ValidationError, match="extra_forbidden"):
        make_error("E-01", "extra", invented=True)


def test_json_line_stable_utf8_lf_and_alias():
    payload = EXAMPLES["SubmitRecord"]
    a = SubmitRecord.model_validate(payload)
    b = SubmitRecord.model_validate(dict(reversed(list(payload.items()))))
    a.answer["中文"] = {"b": 2, "a": 1}
    b.answer["中文"] = {"a": 1, "b": 2}
    line = to_json_line(a)
    assert line == to_json_line(b) == canonical_json(a.model_dump(mode="json")) + "\n"
    assert line.endswith("\n") and line.count("\n") == 1 and "\r" not in line
    assert "中文" in line and "\\u4e2d" not in line
    rewritten = json.loads(line)["rewritten"]["synthetic_area_m2"]
    assert set(rewritten) == {"from", "to", "ref"}
    assert "from_" not in rewritten
    assert line.encode("utf-8").decode("utf-8") == line


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_numbers_rejected(value):
    payload = copy.deepcopy(EXAMPLES["InputRecord"])
    payload["declared"]["pixel_size_m"] = value
    with pytest.raises(ValidationError, match="finite_number"):
        MODELS["InputRecord"].model_validate(payload)
    # Any/free mappings still go through canonical_json's JSON-number check.
    model = Observation(status="ok", tool="synthetic", step=0, result={"value": value})
    with pytest.raises(ValueError, match="Out of range"):
        to_json_line(model)
