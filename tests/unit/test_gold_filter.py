"""Whole-sample filtering and immutable, source-validated cache snapshots."""

import json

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
