"""Pure, deterministic plan order and strict protocol boundaries."""

from collections import Counter
from pathlib import Path

import pytest

from ddagent.config import ExpPlanConfig, load_exp_plan
from ddagent.experiments.plan import expand_plan

ROOT = Path(__file__).resolve().parents[2]


def example():
    return load_exp_plan(ROOT / "configs/exp_plan_1126.example.yaml")


def test_deterministic_same_rng_interleave_and_repetitions():
    import random

    plan = example()
    ids = [f"fabricated_{n}_task0" for n in range(8)]
    expanded = expand_plan(plan, ids)
    assert expanded == expand_plan(plan, ids)
    assert len(expanded) == 96
    assert [u.order_idx for u in expanded] == list(range(96))
    sequences = []
    for rep in (1, 2, 3):
        units = [u for u in expanded if u.rep == rep]
        rng = random.Random(20261126 + rep)
        shuffled = ids.copy()
        rng.shuffle(shuffled)
        sequences.append([u.task_id for u in units[::4]])
        assert sequences[-1] == shuffled
        for q in shuffled:
            groups = plan.groups.copy()
            rng.shuffle(groups)
            assert [u.group for u in units if u.task_id == q] == groups
        assert Counter((u.task_id, u.group) for u in units) == Counter((q, g) for q in ids for g in plan.groups)
    assert len({tuple(s) for s in sequences}) == 3


@pytest.mark.parametrize("update", [
    {"reps": 1}, {"reps": True}, {"reps": "3"}, {"groups": []}, {"groups": ["G1", "G1"]},
    {"unknown": 1}, {"concurrency": {"sessions": 5}}, {"infra_retry": {"max_reruns": 2}},
    {"order": {"shuffle_tasks_per_rep": 1, "interleave_groups": True, "seed_from_prereg": "order_seed"}},
])
def test_invalid_formal_plan_refused(update):
    with pytest.raises(ValueError):
        ExpPlanConfig.model_validate({**example().model_dump(), **update})


def test_dev_one_rep_is_explicit_and_no_duplicate_tasks():
    plan = ExpPlanConfig.model_validate({**example().model_dump(), "split": "dev", "reps": 1})
    assert len(expand_plan(plan, ["fabricated_task0"])) == 4
    with pytest.raises(ValueError):
        expand_plan(plan, ["fabricated_task0", "fabricated_task0"])
