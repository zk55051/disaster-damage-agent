"""Deterministic, public-only experiment selection and interleaving (05 §3)."""

import random
from dataclasses import asdict, dataclass
from pathlib import Path

from ddagent.config import ExpPlanConfig, load_exp_plan
from ddagent.data.io import read_json
from ddagent.hashing import canonical_json, sha256_file_uncached, sha256_text
from ddagent.ids import validate_task_id
from ddagent.prereg.selection import identity, select
from ddagent.prereg.snapshot import project_paths
from ddagent.prereg.verify import verify
from ddagent.schemas.public_task import PublicTask

ExperimentPlan = ExpPlanConfig


@dataclass(frozen=True)
class RunUnit:
    rep: int
    order_idx: int
    task_id: str
    group: str
    run_id: str


def expand_plan(plan: ExpPlanConfig, task_ids: list[str], *, order_seed: int = 20261126) -> list[RunUnit]:
    plan = ExpPlanConfig.model_validate(plan.model_dump())
    if not task_ids or len(task_ids) != len(set(task_ids)) or type(order_seed) is not int:
        raise ValueError("unique nonempty task IDs and integer seed required")
    for task_id in task_ids:
        validate_task_id(task_id)
        from ddagent.dora_bridge.paths import safe_leaf

        safe_leaf(task_id)
    units = []
    for rep in range(1, plan.reps + 1):
        rng = random.Random(order_seed + rep)
        tasks = list(task_ids)
        rng.shuffle(tasks)
        for task_id in tasks:
            groups = list(plan.groups)
            rng.shuffle(groups)
            for group in groups:
                units.append(RunUnit(rep, len(units), task_id, group, f"{plan.exp_id}-{group}-rep{rep}"))
    return units


def prepare(root: Path, plan_file: str | Path, *, paths_config="configs/paths.yaml", preregistration=None) -> dict:
    root = root.resolve()
    location = Path(plan_file)
    location = location if location.is_absolute() else root / location
    plan = load_exp_plan(location)
    paths = project_paths(root, paths_config)
    source, separator, key = plan.task_list.partition("#")
    if not separator or key != f"{plan.split}_task_ids":
        raise ValueError("task_list must name the exact split task IDs")
    source_file = (root / source).resolve()
    partition = read_json(paths.event_split)
    ids = partition[f"{plan.split}_task_ids"]
    binding, warnings = None, []
    seed, bootstrap_seed = 20261126, 20261127
    if plan.split == "test" or preregistration is not None:
        selected = select(root, paths.preregistration, preregistration)
        if source_file != selected:
            raise ValueError("plan task_list and selected preregistration differ")
        checked = verify(root, paths_config=paths_config, preregistration=selected)
        if not checked["ok"]:
            raise ValueError("test plan requires valid stage 1 and stage 2")
        registration = read_json(selected)
        if registration["stage1"]["test_task_ids"] != ids:
            raise ValueError("plan selection differs from registration")
        if registration["stage2"]["file_sha256"]["configs/exp_plan_1126.yaml"] != sha256_file_uncached(location):
            raise ValueError("plan bytes differ from frozen plan")
        binding, warnings = identity(root, selected), checked["warnings"]
        seed = registration["stage1"]["seeds"]["order_seed"]
        bootstrap_seed = registration["stage1"]["seeds"]["bootstrap_seed"]
    elif source_file != paths.event_split:
        raise ValueError("development plan must use event_split#dev_task_ids")
    if set(partition["dev_events"]) & set(partition["test_events"]):
        raise ValueError("split events overlap")
    public = {}
    for task_id in ids:
        from ddagent.ledger.store import child

        path = child(paths.public_tasks, plan.split, task_id + ".json")
        task = PublicTask.model_validate(read_json(path))
        if task.task_id != task_id or task.split != plan.split or task.event_id not in partition[f"{plan.split}_events"]:
            raise ValueError("manifest identity differs from plan")
        public[task_id] = {"event_id": task.event_id, "sha256": sha256_file_uncached(path)}
    units = expand_plan(plan, ids, order_seed=seed)
    config_file = Path(paths_config)
    return {"exp_id": plan.exp_id, "split": plan.split, "plan": plan.model_dump(mode="json"),
            "project_root": str(root), "paths_config": str(config_file if config_file.is_absolute() else root / config_file),
            "plan_sha256": sha256_file_uncached(location), "preregistration": binding,
            "task_ids": ids, "task_ids_sha256": sha256_text(canonical_json(ids)),
            "event_split_sha256": sha256_file_uncached(paths.event_split), "public": public,
            "order_seed": seed, "bootstrap_seed": bootstrap_seed, "warnings": warnings,
            "units": [asdict(unit) for unit in units],
            "estimated_calls": {"sessions": len(units), "llm_turns_upper_bound": len(units) * 25,
                                "basis": "25 turns/session; tool calls depend on model batches"}}
