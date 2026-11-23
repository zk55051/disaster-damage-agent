"""Cross-source identity collisions use fabricated metadata and existing rasters."""

import copy
import json

import pytest

from ddagent.data.dora_compat import TASKS
from ddagent.data.gold import iter_gold_tasks, select_gold_tasks
from ddagent.data.io import json_bytes, publish_files
from ddagent.data.public_manifest import prepare_manifests
from ddagent.data.task_identity import native_task_id, project_task_id, select_task_records
from ddagent.eval.gold_filter import filter_gold
from ddagent.eval.official import make_record, parse_official
from ddagent.eval.steps import dora_records, steps_from_dora_run


def add_cross_source_sample(data):
    source = data / "tasks" / (TASKS["t1"] + ".json")
    sample = copy.deepcopy(json.loads(source.read_text(encoding="utf-8"))[0])
    sample["tasks"] = sample["tasks"][:1]
    sample["tasks"][0].update(task_category="Synthetic second source", task_category_code="T2")
    target = data / "tasks" / (TASKS["t2"] + ".json")
    rows = json.loads(target.read_text(encoding="utf-8"))
    rows.append(sample)
    target.write_bytes(json_bytes(rows))
    return sample


def test_explicit_scope_is_unique_reversible_and_legacy_ambiguity_fails():
    sample = "synthetic_same_scene__source__r001"
    native = sample + "_task0"
    ids = [project_task_id(code, sample, 0) for code in ("t1", "t2")]
    assert ids == ["t1__" + native, "t2__" + native]
    rows = dict(zip(ids, ("first", "second"), strict=True))
    assert select_task_records(rows, ids) == rows
    assert native_task_id(ids[0], sample, "T1") == native
    assert native_task_id(native, sample, "T1") == native
    with pytest.raises(ValueError, match="ambiguous"):
        select_task_records(rows, [native])
    with pytest.raises(ValueError, match="mismatch"):
        native_task_id(ids[0], sample, "T2")
    with pytest.raises(ValueError, match="both"):
        select_task_records({ids[0]: 1}, [ids[0], native])
    with pytest.raises(ValueError, match="unknown"):
        project_task_id("t9", sample, 0)
    with pytest.raises(ValueError, match="index"):
        project_task_id("t1", sample, True)


def test_cross_source_gold_and_public_manifests_keep_both(mini_data, event_overrides, tmp_path):
    sample = add_cross_source_sample(mini_data)
    ids = [project_task_id(code, sample["sample_id"], 0) for code in ("t1", "t2")]
    assert len(list(iter_gold_tasks(mini_data))) == 8
    selected = select_gold_tasks(mini_data, ids)
    assert selected[ids[0]][0].stem == TASKS["t1"]
    assert selected[ids[1]][0].stem == TASKS["t2"]
    documents = prepare_manifests(mini_data, tmp_path / "public", "dev", ids, event_overrides)
    publish_files(documents)
    public = [json.loads(p.read_text(encoding="utf-8")) for p in documents]
    assert {p["task_id"] for p in public} == set(ids)
    assert {p["sample_id"] for p in public} == {sample["sample_id"]}
    assert len({p["source_sha256"] for p in public}) == 2
    with pytest.raises(ValueError, match="ambiguous"):
        prepare_manifests(mini_data, tmp_path / "ambiguous", "dev",
                          [sample["sample_id"] + "_task0"], event_overrides)
    assert not (tmp_path / "ambiguous").exists()
    filtered = filter_gold(mini_data / "tasks", ids, tmp_path / "gold")
    assert all((filtered / (TASKS[code] + ".json")).is_file() for code in ("t1", "t2"))
    assert json.loads((filtered / "filter_manifest.json").read_text(encoding="utf-8"))["task_ids"] == ids


def test_official_scores_and_record_readers_preserve_category_scope(tmp_path):
    sid = "synthetic_collision_01"
    native = sid + "_task0"
    ids = [project_task_id(code, sid, 0) for code in ("t1", "t2")]
    output = {"full": {}}
    for code, score in (("t1", .25), ("t2", .75)):
        output["full"][code] = {"tasks": [{"sample_id": sid, "task_idx": 0,
            "task_score": score, "field_scores": {"area": score},
            **dict.fromkeys(("t_any", "t_ord", "t_em", "par_acc", "eff"), 1)}]}
        record = make_record({"task_id": project_task_id(code, sid, 0), "sample_id": sid,
            "task_category": "Synthetic " + code, "task_category_code": code, "question": "Synthetic?"},
            {"area": score}, [{"call": "calc.div", "args": {"a": score, "b": 1},
                               "obs": {"ratio": score}}], None, 0)
        assert record["question_id"] == native
        directory = tmp_path / TASKS[code]
        directory.mkdir()
        (directory / "benchmark.jsonl").write_bytes(json_bytes(record))
    scores_file = tmp_path / "official.json"
    scores_file.write_bytes(json_bytes(output))
    scores = parse_official(scores_file, ids)
    assert [scores[q].task_score for q in ids] == [.25, .75]
    records = dora_records(tmp_path, ids)
    assert [records[q]["predicted_answer"]["area"] for q in ids] == [.25, .75]
    assert [steps_from_dora_run(tmp_path, q)[0].values["ratio"] for q in ids] == [.25, .75]
    with pytest.raises(ValueError, match="ambiguous"):
        parse_official(scores_file, [native])
    with pytest.raises(ValueError):
        dora_records(tmp_path)
    output["full"]["t1"]["tasks"].append(output["full"]["t1"]["tasks"][0])
    scores_file.write_bytes(json_bytes(output))
    with pytest.raises(ValueError, match="duplicate"):
        parse_official(scores_file, ids)
