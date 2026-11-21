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
