"""Development-only CLI gates are enforced before any gold access."""

import json

import pytest

from ddagent.eval.selftest import selftest
from tests.unit.test_data_cli import run


@pytest.mark.parametrize("ids", [[], ["synthetic_a_task0"], ["synthetic_a_task0"] * 3,
                                 [f"synthetic_a_task{i}" for i in range(4)]])
def test_selftest_requires_three_unique_ids_before_config(tmp_path, ids):
    with pytest.raises(ValueError):
        selftest(tmp_path, ids)


def test_selftest_rejects_heldout_before_gold_access(synthetic_project, monkeypatch):
    import ddagent.eval.selftest as module

    root = synthetic_project
    split = json.loads((root / "configs/event_split.json").read_text(encoding="utf-8"))
    ids = split["dev_task_ids"][:2] + split["test_task_ids"][:1]

    def forbidden(*args, **kwargs):
        pytest.fail("gold must not be opened for a heldout selftest")

    monkeypatch.setattr(module, "filter_gold", forbidden)
    with pytest.raises(ValueError, match="development"):
        selftest(root, ids)
    assert not (root.parent / "gold_root").exists()
    result = run(root, "eval", "selftest", "--task-ids", *ids)
    assert result.returncode == 1 and "development" in result.stderr
    assert "Traceback" not in result.stderr


def test_selftest_argparse_requires_task_ids(tmp_path):
    result = run(tmp_path, "eval", "selftest")
    assert result.returncode == 2 and "--task-ids" in result.stderr


def test_convert_and_strict_cli_missing_runs_preserve_full_split(synthetic_project):
    import shutil
    from pathlib import Path

    from ddagent.eval.steps import dora_records
    from tests.unit.test_to_dora import publish_dev

    root = synthetic_project
    paths, ids = publish_dev(root)
    shutil.copyfile(Path(__file__).parents[2] / "configs/tool_contracts.json", root / "configs/tool_contracts.json")
    for args in (["eval", "convert", "--run-id", "missing", "--split", "dev"],
                 ["eval", "strict", "--run-id", "missing"]):
        completed = run(root, *args)
        assert completed.returncode == 0, completed.stderr
        assert "question" not in completed.stdout
    records = dora_records(paths.eval_root / "missing/dora_raw", ids)
    strict = json.loads((paths.eval_root / "missing/strict.json").read_text(encoding="utf-8"))
    assert set(records) == {r["task_id"] for r in strict["questions"]} == set(ids)
    assert strict["summary"]["completion_rate"]["value"] == 0


def test_t14_argparse_and_input_failure_are_nonzero(tmp_path):
    assert run(tmp_path, "eval", "convert", "--run-id", "missing").returncode == 2
    result = run(tmp_path, "eval", "strict", "--run-id", "missing")
    assert result.returncode == 1 and "Traceback" not in result.stderr
