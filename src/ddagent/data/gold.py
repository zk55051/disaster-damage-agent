"""Evaluation/data-side gold access only. 网关侧禁止导入。"""

from collections.abc import Iterator
from pathlib import Path

from ddagent.data.dora_compat import TASKS, iter_steps
from ddagent.data.io import contained_path, read_json, safe_relative
from ddagent.data.task_identity import project_task_id, select_task_records
from ddagent.hashing import sha256_file


def load_gold_samples(data_full: str | Path, task_stem: str) -> list[dict]:
    stem = TASKS.get(task_stem, task_stem)
    relative = safe_relative(stem + ".json")
    if len(relative.parts) != 1:
        raise ValueError("task stem must be a filename stem")
    samples = read_json(contained_path(Path(data_full), Path("tasks") / relative))
    if not isinstance(samples, list) or any(not isinstance(s, dict) for s in samples):
        raise ValueError("task file must contain a list of samples")
    return samples


def source_task_hashes(data_full: str | Path) -> dict[str, str]:
    root = Path(data_full)
    tasks = contained_path(root, "tasks")
    files = sorted(tasks.glob("*.json"))
    if not files:
        raise ValueError("no task files")
    return {p.name: sha256_file(contained_path(root, Path("tasks") / p.name)) for p in files}


def iter_gold_samples(data_full: str | Path) -> Iterator[tuple[Path, dict]]:
    root = Path(data_full)
    for filename in source_task_hashes(root):
        source = root / "tasks" / filename
        for sample in load_gold_samples(root, source.stem):
            if not isinstance(sample.get("sample_id"), str) or not isinstance(sample.get("tasks"), list):
                raise ValueError("sample requires sample_id and tasks")
            yield source, sample


def iter_gold_tasks(data_full: str | Path) -> Iterator[tuple[Path, dict, int, dict]]:
    seen = set()
    for source, sample in iter_gold_samples(data_full):
        for index, task in enumerate(sample["tasks"]):
            task_id = project_task_id(source.stem, sample['sample_id'], index)
            if task_id in seen:
                raise ValueError("duplicate question_id within a task source")
            seen.add(task_id)
            if not isinstance(task, dict):
                raise ValueError("task must be a mapping")
            yield source, sample, index, task


def select_gold_tasks(data_full: str | Path, task_ids: list[str]) -> dict[str, tuple[Path, dict, int, dict]]:
    """Select by explicit source scope; legacy IDs require global uniqueness."""
    records = {project_task_id(source.stem, sample["sample_id"], index): (source, sample, index, task)
               for source, sample, index, task in iter_gold_tasks(data_full)}
    return select_task_records(records, task_ids)


def get_gold_task(task_id: str, data_full: str | Path | None = None) -> dict:
    if data_full is None:
        from ddagent.config import load_paths

        data_full = load_paths("configs/paths.yaml").data_full
    return select_gold_tasks(data_full, [task_id])[task_id][3]


def iter_gold_steps(task: dict) -> Iterator[dict]:
    if "trajectory" not in task:
        raise ValueError("task requires trajectory")
    yield from iter_steps(task["trajectory"])
