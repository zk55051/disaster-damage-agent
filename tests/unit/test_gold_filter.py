"""Whole-sample filtering and immutable, source-validated cache snapshots."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from ddagent.data.dora_compat import TASKS
from ddagent.eval.gold_filter import filter_gold
from ddagent.hashing import canonical_json, sha256_file, sha256_text


def test_whole_sample_preserves_unselected_task_and_index(mini_data, tmp_path):
    ids = ["synthetic_alpha_01_task1"]
    filtered = filter_gold(mini_data / "tasks", ids, tmp_path / "filtered")
    assert filtered.name == sha256_text(canonical_json(ids))[:12]
    original = json.loads((mini_data / "tasks" / (TASKS["t1"] + ".json")).read_text(encoding="utf-8"))[0]
    samples = json.loads((filtered / (TASKS["t1"] + ".json")).read_text(encoding="utf-8"))
    assert samples == [original] and len(samples[0]["tasks"]) == 2
    assert not (filtered / (TASKS["t2"] + ".json")).exists()
    manifest = json.loads((filtered / "filter_manifest.json").read_text(encoding="utf-8"))
    assert manifest["task_ids"] == ids
    assert manifest["sample_count"] == 1
    assert manifest["sample_counts"] == {"t1": 1}
    assert manifest["question_counts"] == {"t1": 2}
    assert manifest["selected_question_counts"] == {"t1": 1}
    assert manifest["source_tasks_sha256"] == {p.name: sha256_file(p) for p in (mini_data / "tasks").glob("*.json")}


def test_order_independent_cache_is_byte_stable(mini_data, tmp_path):
    ids = ["synthetic_gamma_01_task0", "synthetic_alpha_01_task1"]
    destination = filter_gold(mini_data / "tasks", ids, tmp_path / "filtered")
    before = {p.name: p.read_bytes() for p in destination.iterdir()}
    assert filter_gold(mini_data / "tasks", reversed(ids), tmp_path / "filtered") == destination
    assert before == {p.name: p.read_bytes() for p in destination.iterdir()}


@pytest.mark.parametrize("ids", [[], ["synthetic_missing_task0"],
                                 ["synthetic_alpha_01_task1"] * 2, ["../unsafe_task0"],
                                 ["bad_task01"], ["bad_task-1"], "bad_task0"])
def test_unknown_duplicate_and_unsafe_ids_fail_without_output(mini_data, tmp_path, ids):
    out = tmp_path / "filtered"
    with pytest.raises(ValueError):
        filter_gold(mini_data / "tasks", ids, out)
    assert not out.exists()


@pytest.mark.parametrize("change", ["source", "cache", "extra", "missing"])
def test_cache_cannot_hide_source_changes_or_corruption(mini_data, tmp_path, change):
    ids = ["synthetic_alpha_01_task1"]
    out = tmp_path / "filtered"
    dest = filter_gold(mini_data / "tasks", ids, out)
    target = dest / (TASKS["t1"] + ".json")
    if change == "source":
        source = mini_data / "tasks" / (TASKS["t2"] + ".json")
        source.write_bytes(source.read_bytes() + b"\n")  # Unselected dimension changes still invalidate provenance.
    elif change == "cache":
        target.write_bytes(b"[]\n")
    elif change == "extra":
        (dest / "stale.json").write_bytes(b"[]\n")
    else:
        target.unlink()
    before = {p.name: p.read_bytes() for p in dest.iterdir()}
    with pytest.raises(ValueError, match="cache"):
        filter_gold(mini_data / "tasks", ids, out)
    assert before == {p.name: p.read_bytes() for p in dest.iterdir()}


def test_duplicate_gold_ids_and_invalid_sample_fail(mini_data, tmp_path):
    source = mini_data / "tasks" / (TASKS["t1"] + ".json")
    samples = json.loads(source.read_text(encoding="utf-8"))
    source.write_text(json.dumps(samples + [samples[0]]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        filter_gold(mini_data / "tasks", ["synthetic_alpha_01_task0"], tmp_path / "filtered")


def add_polygon(mini_data, reference="tasks/gold_polygons/nested/square.geojson"):
    source = mini_data / "tasks" / (TASKS["t1"] + ".json")
    samples = json.loads(source.read_text(encoding="utf-8"))
    # Select task1 below, but task0's polygon must still be carried along.
    task = samples[0]["tasks"][0]
    task.update(eval_spec={"boundary": "polygon_iou"}, final_answer={"boundary": reference})
    source.write_text(json.dumps(samples), encoding="utf-8")
    polygon = mini_data / "tasks/gold_polygons/nested/square.geojson"
    polygon.parent.mkdir(parents=True)
    polygon.write_text('{"type":"Polygon","coordinates":[[[0,0],[1,0],[1,1],[0,0]]]}\n', encoding="utf-8")
    return polygon


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_unselected_retained_task_resource_and_manifest(mini_data, tmp_path):
    polygon = add_polygon(mini_data)
    dest = filter_gold(mini_data / "tasks", ["synthetic_alpha_01_task1"], tmp_path / "out")
    relative = "gold_polygons/nested/square.geojson"
    assert (dest / relative).read_bytes() == polygon.read_bytes()
    manifest = json.loads((dest / "filter_manifest.json").read_text(encoding="utf-8"))
    digest = sha256_file(polygon)
    assert manifest["polygon_resources"] == [{"source_path": relative, "output_path": relative,
                                               "source_sha256": digest, "output_sha256": digest}]
    before = snapshot(dest)
    assert filter_gold(mini_data / "tasks", ["synthetic_alpha_01_task1"], tmp_path / "out") == dest
    assert snapshot(dest) == before


@pytest.mark.parametrize("change", ["source", "corrupt", "missing", "extra", "empty_dir", "old_manifest"])
def test_nested_resource_cache_is_immutable(mini_data, tmp_path, change):
    polygon = add_polygon(mini_data)
    ids = ["synthetic_alpha_01_task1"]
    out = tmp_path / "out"
    dest = filter_gold(mini_data / "tasks", ids, out)
    cached = dest / "gold_polygons/nested/square.geojson"
    if change == "source":
        polygon.write_bytes(polygon.read_bytes() + b"\n")
    elif change == "corrupt":
        cached.write_bytes(b"{}")
    elif change == "missing":
        cached.unlink()
    elif change == "extra":
        (cached.parent / "extra.geojson").write_bytes(b"{}")
    elif change == "empty_dir":
        (cached.parent / "empty").mkdir()
    else:
        manifest = dest / "filter_manifest.json"
        content = json.loads(manifest.read_text(encoding="utf-8"))
        del content["polygon_resources"]
        manifest.write_text(json.dumps(content), encoding="utf-8")
    before = snapshot(dest)
    with pytest.raises(ValueError, match="cache"):
        filter_gold(mini_data / "tasks", ids, out)
    assert snapshot(dest) == before


@pytest.mark.parametrize("reference", ["../escape.geojson", "/outside.geojson", "C:\\outside.geojson",
                                        "missing.geojson", "", None])
def test_invalid_polygon_reference_publishes_nothing(mini_data, tmp_path, reference):
    add_polygon(mini_data, reference)
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        filter_gold(mini_data / "tasks", ["synthetic_alpha_01_task1"], out)
    assert not out.exists()


def test_ambiguous_trailing_resource_path_fails(mini_data, tmp_path):
    polygon = add_polygon(mini_data)
    (mini_data / "tasks/square.geojson").write_bytes(polygon.read_bytes())
    with pytest.raises(ValueError, match="ambiguous"):
        filter_gold(mini_data / "tasks", ["synthetic_alpha_01_task1"], tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cache_directory_redirection_is_rejected_without_descent(mini_data, tmp_path, monkeypatch):
    polygon = add_polygon(mini_data)
    ids = ["synthetic_alpha_01_task1"]
    dest = filter_gold(mini_data / "tasks", ids, tmp_path / "out")
    cached = dest / "gold_polygons/nested/square.geojson"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "square.geojson").write_bytes(polygon.read_bytes())
    cached.unlink()
    cached.parent.rmdir()
    if os.name == "nt":
        # Junctions need no symlink privilege and are not is_symlink() in 3.11.
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command",
                        "New-Item -ItemType Junction -Path $env:DDA_TEST_LINK -Target $env:DDA_TEST_TARGET -ErrorAction Stop | Out-Null"],
                       env={**os.environ, "DDA_TEST_LINK": str(cached.parent), "DDA_TEST_TARGET": str(outside)},
                       capture_output=True, check=True, timeout=15)
    else:
        cached.parent.symlink_to(outside, target_is_directory=True)
    iterdir = Path.iterdir
    def no_redirected_enumeration(path):
        assert path.resolve() != outside.resolve(), "cache validation must not scan redirected directories"
        return iterdir(path)
    monkeypatch.setattr(Path, "iterdir", no_redirected_enumeration)
    with pytest.raises(ValueError, match="cache"):
        filter_gold(mini_data / "tasks", ids, tmp_path / "out")
    assert (outside / "square.geojson").read_bytes() == polygon.read_bytes()
