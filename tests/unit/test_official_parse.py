"""Fixtures follow real run_evaluation/full output, never aggregate scores."""

import copy
import json
from types import SimpleNamespace

import pytest

from ddagent.eval.official import make_record, parse_official, run_official


def row(index=1):
    return {"sample_id": "synthetic_alpha_01", "task_idx": index, "task_score": 0.25,
            "field_scores": {"area": 0.25}, "n_scored_fields": 1,
            "t_any": 1.0, "t_ord": 0.5, "t_em": 0.0, "par_acc": 2 / 3, "eff": 0.75}


def output(rows):
    return {"summary_table": "Untrusted aggregate", "dora_score": 0.99, "dimensions": {},
            "full": {"t1": {"dim_score": 0.99, "tasks": rows}}}


def test_parse_only_requested_question_at_original_index(tmp_path):
    path = tmp_path / "eval.json"
    path.write_text(json.dumps(output([row(0), row(1)])), encoding="utf-8")
    parsed = parse_official(path, ["synthetic_alpha_01_task1"])
    assert list(parsed) == ["synthetic_alpha_01_task1"]
    score = parsed["synthetic_alpha_01_task1"]
    assert score.task_score == 0.25 and score.field_scores == {"area": 0.25}
    assert (score.t_any, score.t_ord, score.t_em, score.par_acc, score.eff) == (1, 0.5, 0, 2 / 3, 0.75)


@pytest.mark.parametrize("kind", ["missing", "duplicate", "cross_dimension", "bad_index", "bool_index",
                                  "no_field", "nan", "bool_score", "range", "damaged"])
def test_missing_duplicate_and_damaged_output_rejected(tmp_path, kind):
    doc = output([row()])
    if kind == "missing":
        doc["full"]["t1"]["tasks"] = [row(0)]
    elif kind == "duplicate":
        doc["full"]["t1"]["tasks"].append(row())
    elif kind == "cross_dimension":
        doc["full"]["t2"] = {"tasks": [row()]}
    elif kind in ("bad_index", "bool_index"):
        doc["full"]["t1"]["tasks"][0]["task_idx"] = "1" if kind == "bad_index" else True
    elif kind == "no_field":
        del doc["full"]["t1"]["tasks"][0]["par_acc"]
    elif kind in ("nan", "bool_score", "range"):
        doc["full"]["t1"]["tasks"][0]["eff"] = {"nan": float("nan"), "bool_score": True, "range": 1.1}[kind]
    path = tmp_path / "eval.json"
    path.write_text("{broken" if kind == "damaged" else json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError):
        parse_official(path, ["synthetic_alpha_01_task1"])


def test_all_ignore_task_score_remains_null(tmp_path):
    task = {**row(), "task_score": None, "field_scores": {}, "n_scored_fields": 0}
    path = tmp_path / "eval.json"
    path.write_text(json.dumps(output([task])), encoding="utf-8")
    assert parse_official(path, ["synthetic_alpha_01_task1"])["synthetic_alpha_01_task1"].task_score is None


def test_make_record_exact_fields_copies_input_and_uses_utc():
    meta = {"question_id": "synthetic_alpha_01_task1", "sample_id": "synthetic_alpha_01",
            "task_category": "Synthetic assessment", "task_category_code": "T1", "question": "Synthetic?"}
    answer, traj = {"area": 1.8}, [{"call": "ras.area", "args": {"classes": [3]}, "obs": []}]
    record = make_record(meta, answer, traj, None, 0.5)
    assert set(record) == {"question_id", "task_scoped_question_id", "task_category", "task_category_code",
                           "sample_id", "worker_id", "question", "predicted_answer", "error", "trajectory",
                           "elapsed_time", "timestamp"}
    assert record["task_scoped_question_id"] == "Synthetic assessment::synthetic_alpha_01_task1"
    assert record["timestamp"].endswith("Z") and record["worker_id"] == 0
    answer["area"] = 999
    traj[0]["args"]["classes"].append(4)
    assert record["predicted_answer"] == {"area": 1.8} and record["trajectory"][0]["args"]["classes"] == [3]
    missing = make_record(meta, None, [], "missing_run", 0)
    assert missing["predicted_answer"] is None and missing["error"] == "missing_run"
    with pytest.raises(ValueError):
        make_record(meta, None, [], None, float("nan"))
    with pytest.raises(ValueError, match="mismatch"):
        make_record({**meta, "sample_id": "wrong"}, None, [], None, 0)


@pytest.mark.parametrize("failure", ["exit", "missing", "corrupt", "timeout"])
def test_failed_child_never_reads_or_overwrites_old_output(tmp_path, monkeypatch, failure):
    import subprocess

    import ddagent.eval.official as official

    tasks = tmp_path / "tasks"
    tasks.mkdir()
    out = tmp_path / "eval.json"
    before = json.dumps(output([row()])).encode()
    out.write_bytes(before)
    monkeypatch.setattr(official, "source_provenance", lambda: {})

    def child(command, **kwargs):
        assert "--sanity" in command and "--run" not in command
        assert kwargs["env"]["PYTHONUTF8"] == "1"
        assert "--tau-r" not in command and "--tau-a" not in command
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 900)
        if failure == "corrupt":
            from pathlib import Path

            Path(command[-1]).write_text("{}", encoding="utf-8")
        return SimpleNamespace(returncode=1 if failure == "exit" else 0)

    monkeypatch.setattr(official.subprocess, "run", child)
    with pytest.raises(ValueError):
        run_official(None, tasks, out, sanity=True)
    assert out.read_bytes() == before
    assert not list(tmp_path.glob("official_*"))


def test_cross_dimension_rows_do_not_supply_a_missing_requested_question(tmp_path):
    doc = output([row()])
    doc["full"]["t2"] = {"tasks": [copy.deepcopy(row())]}
    path = tmp_path / "eval.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="missing"):
        parse_official(path, ["synthetic_other_task0"])
