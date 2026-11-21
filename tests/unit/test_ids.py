"""Specification-derived identifier and handle syntax examples (02 §2)."""

import re

import pytest

from ddagent.ids import (
    HandleError,
    InputHandle,
    OutputHandle,
    call_id,
    format_input_handle,
    format_output_handle,
    is_reason_ref,
    looks_like_raw_path,
    new_session_token,
    next_attempt_id,
    parse_handle,
    parse_value_ref,
    session_dir_id,
    validate_attempt_id,
    validate_run_id,
    validate_task_id,
)


@pytest.mark.parametrize("value", [
    "exp1126-G2-rep1", "exp1126-AA-G3-rep1", "exp1126-RREF", "exp1126-RGOLD",
    "demo-20261128", "faults1126-F04-G2", "a", "A" * 64,
])
def test_run_ids(value):
    assert validate_run_id(value) == value


@pytest.mark.parametrize("value", ["", "_run", "-run", ".run", "a" * 65, "a/b", "a\\b", "run\n", "运行"])
def test_bad_run_ids(value):
    with pytest.raises(ValueError, match="run_id"):
        validate_run_id(value)


def test_other_identifier_examples():
    assert validate_task_id("la_palma_volcano_00000516_task0") == "la_palma_volcano_00000516_task0"
    assert validate_attempt_id("a1") == "a1"
    assert call_id(3) == "c-0003"
    assert call_id(0) == "c-0000"
    assert call_id(10000) == "c-10000"
    assert session_dir_id("exp1126-G2-rep1", "la_palma_volcano_00000516_task0", "a1") == (
        "exp1126-G2-rep1__la_palma_volcano_00000516_task0__a1"
    )
    assert session_dir_id("run/测", "sample task0", "a1") == "run____sample_task0__a1"
    tokens = {new_session_token() for _ in range(100)}
    assert len(tokens) == 100
    assert all(re.fullmatch(r"s-[a-f0-9]{16}", token) for token in tokens)
    assert next_attempt_id([]) == "a1"
    assert next_attempt_id(iter(["a10", "a2", "a1"])) == "a11"


@pytest.mark.parametrize("value", ["task0", "_task0", "sample_task", "sample_task-1", "sample_taskx", "x_task1\n"])
def test_bad_task_ids(value):
    with pytest.raises(ValueError, match="task_id"):
        validate_task_id(value)


@pytest.mark.parametrize("value", ["a0", "a01", "a-1", "A1", "1", "a1\n", "a"])
def test_bad_attempts(value):
    with pytest.raises(ValueError, match="attempt_id"):
        validate_attempt_id(value)
    with pytest.raises(ValueError, match="attempt_id"):
        next_attempt_id([value])


@pytest.mark.parametrize("value", [-1, True, 1.2, "3"])
def test_invalid_steps(value):
    with pytest.raises(ValueError, match="step_idx"):
        call_id(value)
    with pytest.raises(HandleError, match="step_idx"):
        format_output_handle(value, "key")


@pytest.mark.parametrize("value", [
    "@in.pre_image.image_path", "@in.post_image.image_path", "@in.osm.hospitals.path",
    "@in.temporal_images.0.image_path", "@in.a", "@in.a_b.c-d.12",
    "@s0.mask_path", "@s2.vector_path", "@s12.vector_path", "@s3.area_m2", "@s999.json", "@s4.0",
])
def test_good_handles(value):
    parsed = parse_handle(value)
    if isinstance(parsed, InputHandle):
        assert format_input_handle(parsed.keypath) == value
    else:
        assert isinstance(parsed, OutputHandle)
        assert format_output_handle(parsed.step, parsed.key) == value


@pytest.mark.parametrize("value", [
    "@s-1.x", "@in.", "@sX.y", "reason:no SAR layer", "@s3.polygons.0.area_m2",
    "@s0.", "@s0.a.b", "@in.a..b", "@in.a/b", "@in.a b", "@s1a.x", "@s1.ä",
    "@in.x\n", "@s1.x\n", "@in", "s0.x", "", "/raw/file.tif",
])
def test_bad_handles(value):
    with pytest.raises(HandleError, match="expected"):
        parse_handle(value)


@pytest.mark.parametrize("value", ["@s3.polygons.0.area_m2", "@s4.polygons.0.area_m2", "@s1.count", "@s0.a_b.c-d"])
def test_value_refs(value):
    parsed = parse_value_ref(value)
    assert parsed.step >= 0
    assert parsed.keypath


@pytest.mark.parametrize("value", ["@in.x", "@s-1.x", "@sX.y", "@s0.", "@s0.a..b", "@s0.x\n", "reason:no SAR layer"])
def test_invalid_value_refs(value):
    with pytest.raises(HandleError, match="expected"):
        parse_value_ref(value)


def test_reference_details():
    assert parse_value_ref("@s3.polygons.0.area_m2").keypath == ("polygons", "0", "area_m2")
    assert parse_handle("@in.temporal_images.0.image_path").keypath == ("temporal_images", "0", "image_path")
    assert format_input_handle(["temporal_images", 0, "image_path"]) == "@in.temporal_images.0.image_path"
    assert format_input_handle("osm.hospitals.path") == "@in.osm.hospitals.path"
    for path in ([], ["a", -1], [True], ["a.b", ""], ["a.b"]):
        with pytest.raises(HandleError):
            format_input_handle(path)
    assert is_reason_ref("reason:no SAR layer")
    assert is_reason_ref("reason:缺少影像")
    assert not any(is_reason_ref(s) for s in ("reason:", "reason:  ", "Reason:x", "@s0.x", "x"))


@pytest.mark.parametrize("value", [
    r"C:\a\b.tif", r"\\server\share", "C:relative", "/a/b.tif", "a/b", r"a\b", "../x",
    "./x", "image.tif", "data.json", "a.abcdef", "a.汉字", "~", "~/image",
    ".hidden", "http://example.org/x", "https://example.org", "httpwhatever",
])
def test_raw_paths(value):
    assert looks_like_raw_path(value)


@pytest.mark.parametrize("value", [
    "@in.pre_image.image_path", "@s0.mask_path", "@not/a/valid/handle", "@s-1.x",
    "optical", "EPSG:4326", "reason:no SAR layer", "", "filename", "a.abcdefg", "Xvalue",
    "bare.geojson",  # Seven letters: outside the literal 02 §2.1 extension heuristic.
])
def test_not_raw_paths(value):
    assert not looks_like_raw_path(value)
