"""Deterministic event separation and capped, stratified heldout selection."""

import pytest


def test_split_reproducible_and_small_holdout_report(mini_data, event_overrides):
    from ddagent.data.inventory import build_inventory
    from ddagent.data.split import split_inventory

    rows, summary = build_inventory(mini_data, event_overrides)
    split = split_inventory(rows, summary["source_tasks_sha256"])
    again = split_inventory(rows[::-1], summary["source_tasks_sha256"])
    assert {k: v for k, v in split.items() if k != "generated_at"} == {
        k: v for k, v in again.items() if k != "generated_at"}
    assert len(split["dev_events"]) == 2 and not set(split["dev_events"]) & set(split["test_events"])
    assert split["test_task_ids"] == split["test_task_ids_all"]
    assert split["diagnostics"]["fewer_than_20"] is True
    assert sum(v["selected"] for v in split["n_by_stratum"].values()) == len(split["test_task_ids"])


def test_large_holdout_stratified_and_capped():
    from ddagent.data.split import split_inventory

    rows = [{"event_id": f"e{i}", "question_id": f"e{i}_01_task{j}", "qualifying": True,
             "task_category_code": "T1" if j % 2 else "T2", "post_modality": "optical"}
            for i in range(10) for j in range(12)]
    result = split_inventory(rows, {})
    assert len(result["dev_events"]) == 3
    assert len(result["test_task_ids_all"]) == 84
    assert len(result["test_task_ids"]) == 30
    assert [v["selected"] for v in result["n_by_stratum"].values()] == [15, 15]
    assert set(result["test_task_ids"]) <= set(result["test_task_ids_all"])


def test_insufficient_events_and_duplicate_ids_rejected():
    from ddagent.data.split import split_inventory

    with pytest.raises(ValueError, match="events"):
        split_inventory([], {})
    row = {"event_id": "e", "question_id": "e_01_task0", "qualifying": True}
    with pytest.raises(ValueError, match="duplicate"):
        split_inventory([row, row], {})
