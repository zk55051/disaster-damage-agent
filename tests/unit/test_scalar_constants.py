"""Public scalar preparation using fabricated text and public task fixtures."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from ddagent.data.scalar_constants import (
    extract_scalar_constants,
    prepare_scalar_overlay,
    write_scalar_overlay,
)
from ddagent.hashing import sha256_text


@pytest.mark.parametrize("text,role,value,unit", [
    ("average debris pile height of 1.25 meters", "depth_m", 1.25, "meters"),
    ("debris depth of 4 meters", "depth_m", 4., "meters"),
    ("1.25 m debris depth", "depth_m", 1.25, "m"),
    ("assuming 1.25 meters average depth", "depth_m", 1.25, "meters"),
    ("uniform 1.25 m depth", "depth_m", 1.25, "m"),
    ("truck capacity of 8 cubic meters", "capacity_m3", 8., "cubic meters"),
    ("8m^3 dump truck loads", "capacity_m3", 8., "m^3"),
    ("8 m³ trucks", "capacity_m3", 8., "m³"),
    ("8-cubic-meter truck trips", "capacity_m3", 8., "-cubic-meter"),
    ("trucks of 8 m³ capacity", "capacity_m3", 8., "m³"),
    ("平均瓦砾堆积深度为1.25米", "depth_m", 1.25, "米"),
    ("卡车容量为8立方米", "capacity_m3", 8., "立方米"),
    ("UNIFORM 1.25 M DEPTH", "depth_m", 1.25, "M"),
])
def test_explicit_metric_forms(text, role, value, unit):
    question = "虚构场景🧪：" + text + "; unrelated code 987."
    rows = extract_scalar_constants(question)
    assert len(rows) == 1
    row = rows[0]
    assert (row["role"], row["value"], row["unit"]) == (role, value, unit)
    assert row["question_sha256"] == sha256_text(question)
    assert question[slice(*row["span"])] == row["excerpt"] == text
    assert row["span"] == [len("虚构场景🧪："), len("虚构场景🧪：") + len(text)]


@pytest.mark.parametrize("text", [
    "debris height of 40 centimeters", "debris depth of 4 feet", "uniform 4 km depth",
    "truck capacity of 8 cubic yards", "8 ft^3 trucks", "8 liters trucks",
    "瓦砾深度为40厘米", "卡车容量为8升", "瓦砾深度为8米^3",
    "debris depth of about 1.25 meters", "about 8 m³ trucks", "not uniform 4 m depth",
    "nonuniform 4 m depth", "debris depth between 1 and 4 meters",
    "debris depth of 4 meters squared", "卡车容量为8立方米/秒",
    "-8 m³ trucks", "+8 m³ trucks", "1,008 m³ trucks", "1e3 m³ trucks",
    "less than 8 m³ trucks", "< 8 m³ trucks", "≈8 m³ trucks",
    "between 4 and 8 m³ trucks", "4 to 8 m³ trucks", "4 to 8 m debris depth",
    "between 4 m³ and 8 m³ trucks", "4 m³ to 8 m³ trucks", "4 – 8 m³ trucks",
    "approx. 8 m³ trucks", "8 m³ trucks approximately", "8 m³ trucks approx.",
    "debris depth of 4 meters approximately", "8 m³ trucks or less", "8 m³ trucks or more",
    "废墟深度为8米左右", "废墟深度为8米以下", "卡车容量为8立方米左右", "卡车容量为8立方米以上",
    "No truck capacity of 8 cubic meters is assumed", "uniform 1 m depth at most",
    "truck capacity of 8 cubic meters is not assumed", "uniform 1 m depth at least",
    "maximum truck capacity of 8 cubic meters", "minimum truck capacity of 8 cubic meters",
    "debris depth of 4 meters per second", "debris depth of 4 meters ±0.2",
    "NaN m³ trucks", "Infinity m³ trucks", "瓦砾深度为１２米",
    "road height of 4 meters; building volume of 8 cubic meters",
    "There are 84 objects and the scene is 1.25 m by 8 m.",
])
def test_near_matches_and_nonmetric_units_are_not_inferred(text):
    assert extract_scalar_constants(text) == []


def test_multiple_roles_and_repeated_mentions_keep_sources():
    question = "uniform 1.25 m depth; 8 m³ trucks; uniform 1.25 m depth; code 99."
    rows = extract_scalar_constants(question)
    assert [(row["role"], row["value"]) for row in rows] == [
        ("depth_m", 1.25), ("capacity_m3", 8.), ("depth_m", 1.25)]
    assert len({tuple(row["span"]) for row in rows}) == 3
    assert all(question[slice(*row["span"])] == row["excerpt"] for row in rows)


@pytest.mark.parametrize("text", [
    "uniform 1.25 m depth; uniform 4 m depth",
    "8 m³ trucks; 9 m³ trucks",
    "uniform 0 m depth",
    "uniform " + "9" * 400 + " m depth",
])
def test_ambiguous_zero_and_nonfinite_values_fail_without_text(text):
    with pytest.raises(ValueError) as caught:
        extract_scalar_constants(text)
    assert text not in str(caught.value)


@pytest.mark.parametrize("value", [True, False, None, 1.25, float("inf"), float("nan")])
def test_question_must_be_text_and_bool_is_not_a_number(value):
    with pytest.raises(TypeError, match="question must be text"):
        extract_scalar_constants(value)


@pytest.fixture
def scalar_project(tmp_path):
    fixture = Path(__file__).resolve().parents[1] / "fixtures/contracts.json"
    base = json.loads(fixture.read_text(encoding="utf-8"))["PublicTask"]
    root = tmp_path / "project"
    configs = root / "configs"
    configs.mkdir(parents=True)
    public = tmp_path / "public_tasks"
    tasks = {}
    for split in ("dev", "test"):
        task = copy.deepcopy(base)
        task.update(task_id=f"synthetic_{split}_task0", split=split,
                    question="Private synthetic marker; uniform 1.25 m depth and 8 m³ trucks.")
        directory = public / split
        directory.mkdir(parents=True)
        (directory / (task["task_id"] + ".json")).write_text(json.dumps(task), encoding="utf-8")
        tasks[split] = task["task_id"]
    paths = {key: str(tmp_path / key) for key in (
        "data_full", "data_public", "gold_root", "runs_root", "cache_root", "bridge_tmp", "eval_root", "artifacts")}
    paths.update(public_tasks=str(public), event_split="configs/event_split.json", preregistration="configs/preregistration.json")
    (configs / "paths.yaml").write_text(yaml.safe_dump(paths), encoding="utf-8")
    (configs / "event_split.json").write_text(json.dumps({split + "_task_ids": [task] for split, task in tasks.items()}), encoding="utf-8")
    return root, public, tasks


@pytest.mark.parametrize("split", ["dev", "test"])
def test_restricted_cli_writes_sidecar_without_printing_text(scalar_project, tmp_path, split):
    root, public, tasks = scalar_project
    output = tmp_path / f"scalars-{split}.json"
    result = subprocess.run([sys.executable, "-m", "ddagent", "data", "extract-scalars", "--split", split,
                             "--out", str(output)], cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
    assert "Private synthetic" not in result.stdout + result.stderr
    summary = json.loads(result.stdout)
    assert summary["tasks"] == 1 and summary["constants"] == 2
    document = json.loads(output.read_text(encoding="utf-8"))
    row = document["entries"][tasks[split]]
    assert row["scalar_constants"] == {"depth": {"role": "depth_m", "value": 1.25},
                                       "capacity": {"role": "capacity_m3", "value": 8.}}
    assert len(row["evidence"]["depth"]) == 1
    original = json.loads((public / split / (tasks[split] + ".json")).read_text(encoding="utf-8"))
    assert "scalar_constants" not in original["metadata"]
    again = subprocess.run([sys.executable, "-m", "ddagent", "data", "extract-scalars", "--split", split,
                             "--out", str(output)], cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert again.returncode == 1 and "Private synthetic" not in again.stdout + again.stderr


def test_scope_and_output_protection(scalar_project, tmp_path):
    _, public, tasks = scalar_project
    with pytest.raises(ValueError, match="fixed task scope"):
        prepare_scalar_overlay(public, "dev", ["missing_task0"])
    document = prepare_scalar_overlay(public, "dev", [tasks["dev"]])
    with pytest.raises(ValueError, match="protected"):
        write_scalar_overlay(document, public / "sidecar.json", [public])
    assert not (public / "sidecar.json").exists()
    output = tmp_path / "new" / "scalars.json"
    write_scalar_overlay(document, output, [public])
    assert output.exists()


def test_alias_refused_before_reading(scalar_project, tmp_path, directory_alias):
    _, public, tasks = scalar_project
    alias = tmp_path / "alias"
    directory_alias(alias, public)
    with pytest.raises(ValueError, match="link|redirect|identity"):
        prepare_scalar_overlay(alias, "dev", [tasks["dev"]])


def test_cli_validation_failure_does_not_echo_question(scalar_project, tmp_path):
    root, public, tasks = scalar_project
    source = public / "dev" / (tasks["dev"] + ".json")
    task = json.loads(source.read_text(encoding="utf-8"))
    task["split"] = "wrong Private synthetic marker"
    source.write_text(json.dumps(task), encoding="utf-8")
    output = tmp_path / "failed.json"
    result = subprocess.run([sys.executable, "-m", "ddagent", "data", "extract-scalars", "--split", "dev",
                             "--out", str(output)], cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 1 and not output.exists()
    assert "Private synthetic" not in result.stdout + result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize("bad_json", [
    '{"question":"Private synthetic marker","question":"duplicate"}',
    '{"question":"Private synthetic marker","extra":NaN}',
])
def test_nonfinite_and_duplicate_source_json_refused_safely(scalar_project, tmp_path, bad_json):
    root, public, tasks = scalar_project
    (public / "dev" / (tasks["dev"] + ".json")).write_text(bad_json, encoding="utf-8")
    output = tmp_path / "failed.json"
    result = subprocess.run([sys.executable, "-m", "ddagent", "data", "extract-scalars", "--split", "dev",
                             "--out", str(output)], cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 1 and not output.exists()
    assert "Private synthetic" not in result.stdout + result.stderr and "Traceback" not in result.stderr


def test_stage2_refused_before_public_reads(scalar_project, tmp_path):
    root, public, _ = scalar_project
    (root / "configs/preregistration.json").write_text('{"stage2":{"frozen":true}}', encoding="utf-8")
    (public / "dev").rename(public / "unavailable-dev")
    output = tmp_path / "failed.json"
    result = subprocess.run([sys.executable, "-m", "ddagent", "data", "extract-scalars", "--split", "dev",
                             "--out", str(output)], cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 1 and not output.exists()
    assert "Traceback" not in result.stderr
