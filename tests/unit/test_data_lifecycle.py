"""Published development questions cannot silently become heldout questions."""

import json

import pytest

from tests.unit.test_data_cli import run


def snapshot(directory):
    return {p.name: p.read_bytes() for p in directory.iterdir()}


def test_published_dev_blocks_incompatible_resplit(synthetic_project, mini_data):
    root = synthetic_project
    tasks = mini_data / "tasks"
    template = json.loads((tasks / "t1_perception_and_assessment.json").read_text(encoding="utf-8"))[0]
    for file in tasks.glob("*.json"):
        file.unlink()
    (tasks / "t1_perception_and_assessment.json").write_text(json.dumps([
        {**template, "sample_id": f"synthetic_event{i}_01"} for i in range(45)
    ]), encoding="utf-8")
    for args in (("inventory",), ("split",), ("public", "--split", "dev"),
                 ("split",), ("public", "--split", "dev")):
        result = run(root, "data", *args)
        assert result.returncode == 0, result.stderr
    split_path = root / "configs/event_split.json"
    before_split = split_path.read_bytes()
    directory = root.parent / "public_tasks/dev"
    before_public = snapshot(directory)
    result = run(root, "data", "split", "--split-seed", "42")
    assert result.returncode == 1 and "published dev" in result.stderr
    assert split_path.read_bytes() == before_split
    assert snapshot(directory) == before_public
    # Valid existing development manifests still permit both normal stages.
    assert run(root, "prereg", "freeze", "--stage", "1").returncode == 0
    from tests.unit.test_prereg import commit

    commit(root)
    assert run(root, "prereg", "freeze", "--stage", "2").returncode == 0


@pytest.mark.parametrize("mutation", ["extra", "event", "missing", "directory"])
def test_stale_dev_rejected_before_publication_or_freeze(synthetic_project, mutation):
    root = synthetic_project
    assert run(root, "data", "public", "--split", "dev").returncode == 0
    directory = root.parent / "public_tasks/dev"
    path = next(directory.glob("*.json"))
    if mutation == "extra":
        split = json.loads((root / "configs/event_split.json").read_text(encoding="utf-8"))
        (directory / (split["test_task_ids"][0] + ".json")).write_bytes(path.read_bytes())
    elif mutation == "event":
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["event_id"] = "synthetic_wrong"
        path.write_text(json.dumps(doc), encoding="utf-8")
    elif mutation == "missing":
        path.unlink()
    else:
        (directory / "unexpected").mkdir()
    before = {p.name: p.read_bytes() if p.is_file() else None for p in directory.iterdir()}
    split_bytes = (root / "configs/event_split.json").read_bytes()
    for args in (("data", "public", "--split", "dev"), ("prereg", "freeze", "--stage", "1")):
        result = run(root, *args)
        assert result.returncode == 1 and "published dev" in result.stderr
        assert not (root / "configs/preregistration.json").exists()
        assert not (root.parent / "public_tasks/test").exists()
        assert (root / "configs/event_split.json").read_bytes() == split_bytes
        assert {p.name: p.read_bytes() if p.is_file() else None for p in directory.iterdir()} == before
