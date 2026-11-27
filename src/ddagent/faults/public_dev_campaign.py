"""N07 public-only selection and scripted rehearsal entry point."""

import secrets
from collections import Counter
from pathlib import Path

from ddagent.data.io import read_json
from ddagent.faults.public_dev import PublicPlanUnsupported, build_public_dev_plan
from ddagent.faults.public_dev_run import run_public_dev_instance
from ddagent.faults.run_faults import prepare_runtime, temporary_signing
from ddagent.gateway.sessions import _assert_public, public_context
from ddagent.hashing import sha256_file_uncached
from ddagent.ledger import store as disk
from ddagent.prereg.snapshot import project_paths
from ddagent.schemas.public_task import PublicTask


def select_public_dev_tasks(tasks: list[dict], scenario: str, *, n: int = 5,
                            preferred_ids: list[str] | None = None,
                            tool_aliases=None) -> dict:
    """Prefer the fixed cohort then lexical task IDs; never inspect any scores."""
    if type(n) is not int or n < 1:
        raise ValueError("N07 selection requires a positive target count")
    preferred = set(preferred_ids or [])
    supported, skipped = [], []
    seen = set()
    for task in sorted(tasks, key=lambda task: (task["task_id"] not in preferred, task["task_id"])):
        _assert_public(task)
        parsed = PublicTask.model_validate(task)
        if parsed.task_id in seen or parsed.split != "dev":
            raise ValueError("N07 requires unique development tasks")
        seen.add(parsed.task_id)
        try:
            plan = build_public_dev_plan({**public_context(parsed), "split": parsed.split}, scenario,
                                         tool_aliases=tool_aliases)
        except PublicPlanUnsupported as exc:
            skipped.append({"task_id": parsed.task_id, "reason": exc.reason})
        else:
            supported.append({"task_id": parsed.task_id, "plan": plan})
    return {"scenario": scenario, "target_n": n, "eligible_n": len(supported),
            "actual_n": min(n, len(supported)), "selected": supported[:n],
            "eligible_unselected": [row["task_id"] for row in supported[n:]],
            "skipped": skipped, "skip_counts": dict(sorted(Counter(row["reason"] for row in skipped).items())),
            "selection_order": "fixed cohort first, then lexical task_id; no scores or reference trajectories",
            "insufficient": len(supported) < n}


async def run_public_dev_faults(root: Path, scenario: str, *, groups=("G1", "G2", "G3"), n=5,
                                mode="scripted", bridge="real", paths_config=None,
                                gateway_config=None, work_root=None, output=None,
                                continuation="llm", llm_config=None, task_ids=None) -> dict:
    """Rehearse without LLM; paid cells require the separately locked campaign.

    Unlike T17 this explicitly permits fewer than five eligible questions. The
    real continuation function is run_public_dev_instance, invoked in locked
    order by the persistent, budget-owning N07 campaign controller.
    """
    if mode != "scripted":
        raise ValueError("N07 paid prefilled execution requires the locked campaign and persistent budget owner")
    if bridge not in {"real", "fake"} or not paths_config or not gateway_config or not work_root:
        raise ValueError("N07 requires explicit dev paths, gateway and fresh owned work root")
    if not groups or len(set(groups)) != len(groups) or set(groups) - {"G1", "G2", "G3"}:
        raise ValueError("invalid N07 groups")
    root = root.resolve()
    paths = project_paths(root, paths_config)
    files = sorted(disk.child(paths.public_tasks, "dev").glob("*.json"))
    tasks = [read_json(path) for path in files]
    if task_ids:
        if len(task_ids) != len(set(task_ids)) or set(task_ids) - {task["task_id"] for task in tasks}:
            raise ValueError("explicit N07 selection must be unique and in dev")
        tasks = [task for task in tasks if task["task_id"] in set(task_ids)]
    selection = select_public_dev_tasks(tasks, scenario, n=n, preferred_ids=task_ids)
    ids = {row["task_id"] for row in selection["selected"]}
    tasks = [task for task in tasks if task["task_id"] in ids]
    batch = "n07-" + secrets.token_hex(6)
    result = {"schema_version": "1.0", "design": "N07_public_dev_v2", "batch_id": batch,
              "scenario": scenario, "n_distinct_questions": len(tasks), "selection": selection,
              "groups": list(groups), "mode": mode, "bridge": bridge, "rows": [],
              "source_public_tasks": {str(path): sha256_file_uncached(path) for path in files},
              "synthetic": True, "included_in_benchmark": False}
    destination = Path(output) if output else root / "artifacts/faults_n07" / (batch + ".json")
    if destination.exists():
        raise ValueError("N07 rehearsal output must be new")
    if tasks:
        runtime = prepare_runtime(root, Path(work_root), tasks, paths.data_public,
                                  bridge=bridge, gateway_config=gateway_config)
        # Original dev metadata remains unchanged. Only private independent
        # copies are renamed/seeded through OwnedFiles at the bridge boundary.
        with temporary_signing(runtime.config):
            await runtime.bridge.start()
            try:
                for task_id in sorted(ids):
                    for group in groups:
                        clean = await run_public_dev_instance(runtime, task_id, scenario, group,
                                                             f"{batch}-{scenario}-{group}-clean", clean=True)
                        row = await run_public_dev_instance(runtime, task_id, scenario, group,
                                                           f"{batch}-{scenario}-{group}-fault")
                        row["control"] = clean
                        if scenario == "F03":
                            row["q2_companion"] = await run_public_dev_instance(runtime, task_id, scenario, group,
                                f"{batch}-{scenario}-{group}-q2", stale=True)
                        result["rows"].append(row)
                        disk.write_json(destination, result)
            finally:
                await runtime.bridge.stop()
    disk.write_json(destination, result)
    return result
