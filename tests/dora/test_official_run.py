"""Real official scripts over temporary copies of generated synthetic tasks."""

import json
import subprocess
import sys
from dataclasses import asdict

import pytest

from ddagent.data.dora_compat import TASKS
from ddagent.eval.gold_filter import filter_gold
from ddagent.eval.official import make_record, parse_official, run_official

pytestmark = pytest.mark.dora


def test_sanity_and_prediction_have_per_question_perfect_scores(mini_data, tmp_path):
    ids = ["synthetic_alpha_01_task1", "synthetic_alpha_02_task0", "synthetic_gamma_01_task0"]
    filtered = filter_gold(mini_data / "tasks", ids, tmp_path / "gold")
    sanity = tmp_path / "sanity.json"
    run_official(None, filtered, sanity, sanity=True)
    run = tmp_path / "run"
    for stem in TASKS.values():
        source = filtered / (stem + ".json")
        if not source.exists():
            continue
        records = []
        for sample in json.loads(source.read_text(encoding="utf-8")):
            for index, task in enumerate(sample["tasks"]):
                qid = f"{sample['sample_id']}_task{index}"
                if qid in ids:
                    meta = {**task, "sample_id": sample["sample_id"], "question_id": qid}
                    records.append(make_record(meta, task["final_answer"], task["trajectory"], None, 0))
        (run / stem).mkdir(parents=True)
        (run / stem / "benchmark.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    evaluated = tmp_path / "eval.json"
    run_official(run, filtered, evaluated)
    for path in (sanity, evaluated):
        parsed = parse_official(path, ids)
        assert set(parsed) == set(ids)
        for score in parsed.values():
            values = asdict(score)
            assert all(v == 1 for k, v in values.items() if k != "field_scores")
            assert all(v == 1 for v in score.field_scores.values())
    # Whole-sample task0 was retained but has no prediction; never included in selected scores.
    full = json.loads(evaluated.read_text(encoding="utf-8"))
    assert full["full"]["t1"]["tasks"][0]["task_score"] == 0


def test_selftest_cli_runs_three_explicit_development_questions(synthetic_project):
    root = synthetic_project
    split = json.loads((root / "configs/event_split.json").read_text(encoding="utf-8"))
    ids = split["dev_task_ids"]
    assert len(ids) == 3
    for args in (["data", "public", "--split", "dev"], ["eval", "selftest", "--task-ids", *ids]):
        result = subprocess.run([sys.executable, "-B", "-m", "ddagent", *args], cwd=root,
                                capture_output=True, text=True, encoding="utf-8", timeout=90)
        assert result.returncode == 0, result.stderr
        assert "Compute this" not in result.stdout + result.stderr
    reports = list((root.parent / "eval_root").glob("selftest_*/selftest.json"))
    assert len(reports) == 1
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    assert set(report["prediction"]) == set(ids)


@pytest.mark.parametrize("offset, expected", [(0, 1.0), (10, 0.0)])
def test_filtered_polygon_scores_real_geometry_at_different_paths(mini_data, tmp_path, offset, expected):
    """Do not let upstream's identical-path shortcut hide a missing gold file."""
    tasks = mini_data / "tasks"
    source = tasks / (TASKS["t1"] + ".json")
    samples = json.loads(source.read_text(encoding="utf-8"))
    task = samples[0]["tasks"][0]
    task["final_answer"] = {"boundary": "tasks/gold_polygons/nested/square.geojson"}
    task["eval_spec"] = {"boundary": "polygon_iou"}
    source.write_text(json.dumps(samples), encoding="utf-8")

    def square(x):
        return {"type": "Polygon", "coordinates": [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]]}

    polygon = tasks / "gold_polygons/nested/square.geojson"
    polygon.parent.mkdir(parents=True)
    polygon.write_text(json.dumps(square(0)), encoding="utf-8")
    run = tmp_path / "prediction"
    (run / TASKS["t1"]).mkdir(parents=True)
    (run / "different_prediction.geojson").write_text(json.dumps(square(offset)), encoding="utf-8")
    qid = f"{samples[0]['sample_id']}_task0"
    meta = {**task, "sample_id": samples[0]["sample_id"], "question_id": qid}
    record = make_record(meta, {"boundary": "different_prediction.geojson"}, task["trajectory"], None, 0)
    (run / TASKS["t1"] / "benchmark.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    filtered = filter_gold(tasks, [qid], tmp_path / "filtered")
    for name, root in (("original", tasks), ("filtered", filtered)):
        output = tmp_path / f"{name}.json"
        run_official(run, root, output)
        assert parse_official(output, [qid])[qid].task_score == expected
