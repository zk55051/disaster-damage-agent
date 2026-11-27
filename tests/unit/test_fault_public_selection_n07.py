"""N07 selection is public, deterministic and independent of result scores."""

import copy
import json
from pathlib import Path

import pytest

from ddagent.cli import build_parser
from ddagent.faults.public_dev_campaign import select_public_dev_tasks

ROOT = Path(__file__).resolve().parents[2]


def tasks():
    values = json.loads((ROOT / "tests/fixtures/fault_tasks.json").read_text(encoding="utf-8"))["tasks"]
    result = copy.deepcopy(values[:3])
    for task in result:
        task["question"] = "Estimate the area and count of totally destroyed buildings."
        task["answer_fields"] = {"destroyed_building_area_m2": "scalar_continuous",
                                 "destroyed_building_count": "scalar_count"}
        task["metadata"]["classes"] = {"building_damage": task["metadata"]["classes"]}
    return result


def test_selection_records_shortfall_and_never_mutates_public_tasks():
    public = tasks()
    before = copy.deepcopy(public)
    preferred = [public[2]["task_id"]]
    selected = select_public_dev_tasks(public, "F06", preferred_ids=preferred)
    assert selected["actual_n"] == selected["eligible_n"] == 3
    assert selected["target_n"] == 5 and selected["insufficient"]
    assert selected["selected"][0]["task_id"] == preferred[0]
    assert public == before
    again = select_public_dev_tasks(list(reversed(public)), "F06", preferred_ids=preferred)
    assert again == selected


def test_unsupported_scenario_reports_zero_instead_of_fabricating_questions():
    selected = select_public_dev_tasks(tasks(), "F09")
    assert selected["actual_n"] == 0 and not selected["selected"]
    assert selected["skip_counts"] == {"f09_no_complete_supported_answer_chain": 3}


@pytest.mark.parametrize("mutation", ["test", "duplicate", "protected"])
def test_selection_rejects_nondev_duplicates_or_private_fields(mutation):
    public = tasks()
    if mutation == "test":
        public[0]["split"] = "test"
    elif mutation == "duplicate":
        public[1]["task_id"] = public[0]["task_id"]
    else:
        public[0]["metadata"]["trajectory"] = []
    with pytest.raises(ValueError):
        select_public_dev_tasks(public, "F06")


def test_selection_uses_actual_exposed_tools():
    selected = select_public_dev_tasks(tasks(), "F06", tool_aliases={"seg_building_damage"})
    assert selected["actual_n"] == 0
    assert selected["skip_counts"] == {"required_tool_not_in_runtime_surface": 3}


def test_cli_explicit_design_keeps_t17_default_and_accepts_small_n():
    parser = build_parser()
    assert parser.parse_args(["faults", "run", "--scenario", "F04"]).design == "t17"
    args = parser.parse_args(["faults", "run", "--scenario", "F05", "--design", "public_dev_v2",
                              "--mode", "scripted", "--bridge", "real", "--n", "1"])
    assert args.design == "public_dev_v2" and args.n == 1 and args.bridge == "real"
