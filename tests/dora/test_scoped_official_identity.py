"""Pinned evaluator keeps cross-source same-native-ID synthetic cases separate."""

import json

import pytest

from ddagent.data.dora_compat import TASKS
from ddagent.data.io import json_bytes
from ddagent.data.task_identity import project_task_id
from ddagent.eval.gold_filter import filter_gold
from ddagent.eval.official import make_record, parse_official, run_official
from tests.unit.test_scoped_task_identity import add_cross_source_sample

pytestmark = pytest.mark.dora


def test_real_official_evaluator_scores_both_source_scopes(mini_data, tmp_path):
    sample = add_cross_source_sample(mini_data)
    ids = [project_task_id(code, sample["sample_id"], 0) for code in ("t1", "t2")]
    filtered = filter_gold(mini_data / "tasks", ids, tmp_path / "filtered")
    for code, identifier in zip(("t1", "t2"), ids, strict=True):
        row = json.loads((filtered / (TASKS[code] + ".json")).read_text(encoding="utf-8"))[0]
        task = row["tasks"][0]
        answer = task["final_answer"] if code == "t1" else None
        record = make_record({**task, "sample_id": row["sample_id"], "question_id": identifier},
                             answer, task["trajectory"], None if code == "t1" else "synthetic failure", 0)
        assert record["question_id"] == sample["sample_id"] + "_task0"
        directory = tmp_path / "run" / TASKS[code]
        directory.mkdir(parents=True)
        (directory / "benchmark.jsonl").write_bytes(json_bytes(record))
    output = tmp_path / "official.json"
    run_official(tmp_path / "run", filtered, output)
    scores = parse_official(output, ids)
    assert scores[ids[0]].task_score == 1.0
    assert scores[ids[1]].task_score == 0.0
