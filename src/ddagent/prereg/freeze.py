"""Initial two-stage freeze (05 §6); formal invocations belong to the human."""

import re
from pathlib import Path

from ddagent.data.io import json_bytes, publish_files, read_json
from ddagent.hashing import canonical_json, sha256_bytes, sha256_text
from ddagent.hashing import sha256_file_uncached as sha256_file
from ddagent.prereg.snapshot import (
    AUDIT_DOCS,
    INFRA_POLICY,
    code_snapshot,
    git,
    project_paths,
    protocol_snapshot,
)
from ddagent.timeutil import utc_now_iso


def freeze(project_root: str | Path, *, stage: int, paths_config: str | Path = "configs/paths.yaml",
           new_version: str | None = None, parent_preregistration: str | Path | None = None,
           reason: str | None = None, supersedes_runs: list[str] | None = None) -> dict:
    root = Path(project_root).resolve()
    paths = project_paths(root, paths_config)
    from ddagent.prereg.selection import check_parent, select

    parent = select(root, paths.preregistration, parent_preregistration)
    target = paths.preregistration
    if new_version is not None:
        if stage != 2 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", new_version) or not reason or not reason.strip():
            raise ValueError("versioned stage 2 requires a safe version and a repair reason")
        target = select(root, root / "configs" / f"preregistration.{new_version}.json")
        if target.exists() or target.resolve() == parent:
            raise ValueError("new registration version already exists; never overwrite")
    elif parent_preregistration is not None or reason is not None or supersedes_runs is not None:
        raise ValueError("revision options require new_version")
    existing = read_json(parent) if parent.exists() else {"schema_version": "1.0"}
    if stage == 1:
        if "stage1" in existing or "stage2" in existing:
            raise ValueError("stage 1 is immutable and already frozen")
        # Gold imports are deliberately local; verification is safe for gateway callers.
        from ddagent.data.event_deviation import recorded_deviation
        from ddagent.data.gold import source_task_hashes
        from ddagent.data.inventory import build_inventory, verify_planning_whitelist
        from ddagent.data.public_manifest import prepare_manifests
        from ddagent.data.split import split_inventory

        split = read_json(paths.event_split)
        ids = split["test_task_ids"]
        if not ids or len(ids) != len(set(ids)) or set(ids).intersection(split["dev_task_ids"]):
            raise ValueError("invalid or overlapping frozen task IDs")
        if set(split["dev_events"]).intersection(split["test_events"]):
            raise ValueError("overlapping split events")
        sources = source_task_hashes(paths.data_full)
        if sources != split["source_tasks_sha256"]:
            raise ValueError("source tasks changed since splitting")
        override_file = root / "configs/event_map.overrides.json"
        overrides = read_json(override_file) if override_file.exists() else {}
        audit = split.get("event_count_deviation")
        deviation = recorded_deviation(audit)
        rows, summary = build_inventory(paths.data_full, overrides, event_count_deviation=deviation,
                                         header_scope=split.get("header_scope", "all"))
        if deviation is not None and summary["event_count_deviation"] != audit:
            raise ValueError("event-count deviation audit changed since splitting")
        # Legacy direct-function synthetic splits predate inventory gate evidence.
        # A CLI-produced split must retain and revalidate its inventory approval.
        inventory_summary = paths.artifacts / "inventory" / "summary.json"
        if "header_scope" in split and not inventory_summary.exists():
            raise ValueError("CLI event split requires its inventory approval evidence")
        if inventory_summary.exists():
            prior = read_json(inventory_summary)
            if prior.get("event_count_deviation") != audit:
                raise ValueError("event-count deviation differs from inventory")
            if (not summary["event_count_matches_45"] and audit is None) or not prior.get("whitelist_coverage_target_met"):
                raise ValueError("inventory requires 45 events or an explicit deviation and >=95% coverage")
            if prior.get("header_scope", "all") != split.get("header_scope", "all"):
                raise ValueError("inventory header scope differs from split")
            if verify_planning_whitelist(prior, rows) != split.get("planning_whitelist"):
                raise ValueError("planning whitelist differs from split")
        expected_split = split_inventory(rows, sources, split_seed=split["split_seed"], sample_seed=split["sample_seed"],
                                         event_count_deviation=audit, header_scope=split.get("header_scope"))
        for key in ("dev_events", "test_events", "dev_task_ids", "test_task_ids_all", "test_task_ids", "n_by_stratum"):
            if split[key] != expected_split[key]:
                raise ValueError("event split does not match preregistered selection rules")
        # Validate an existing dev publication before preparing any frozen output.
        # This does not publish a missing dev directory.
        prepare_manifests(paths.data_full, paths.public_tasks, "dev", split["dev_task_ids"], overrides)
        documents = prepare_manifests(paths.data_full, paths.public_tasks, "test", ids, overrides, allow_test=True)
        destination = paths.public_tasks / "test"
        if destination.exists() and any(destination.iterdir()):
            raise ValueError("test manifest destination already contains files")
        stage1 = {"generated_at": utc_now_iso(), "test_task_ids": ids,
                  "test_task_ids_sha256": sha256_text(canonical_json(ids)),
                  "event_split_sha256": sha256_file(paths.event_split),
                  "seeds": {"split_seed": split["split_seed"], "sample_seed": split["sample_seed"],
                            "order_seed": 20261126, "bootstrap_seed": 20261127},
                  "audit_sha256": {p: sha256_file(root / p) for p in AUDIT_DOCS},
                  "rules": {"net_gain_threshold": (15 * len(ids) + 99) // 100,
                            "answer_retries": 2, "session_deadline_s": 720, "max_llm_turns": 25},
                  "infra_policy": INFRA_POLICY,
                  "public_tasks_sha256": {path.name: sha256_bytes(content) for path, content in documents.items()}}
        if audit is not None:
            stage1["event_count_deviation"] = audit
        record = {"schema_version": "1.0", "stage1": stage1, "stage1_sha256": sha256_text(canonical_json(stage1))}
        documents[paths.preregistration] = json_bytes(record)
        publish_files(documents)
        return record
    if stage != 2:
        raise ValueError("stage must be 1 or 2")
    if "stage2" in existing and new_version is None:
        raise ValueError("stage 2 is immutable under Q-006; create a new version with --new-version")
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("stage 2 requires a clean Git working tree; commit stage 1 first")
    # Stage 1 must be committed, even when a user has ignored the prereg file.
    try:
        relative = parent.relative_to(root).as_posix()
    except ValueError:
        raise ValueError("preregistration must be inside the Git project") from None
    if git(root, "show", f"HEAD:{relative}") != parent.read_text(encoding="utf-8").strip():
        raise ValueError("stage 1 must be committed")
    if git(root, "show", "HEAD:configs/exp_plan_1126.yaml") != (root / "configs/exp_plan_1126.yaml").read_text(encoding="utf-8").strip():
        raise ValueError("experiment plan must be committed")
    from ddagent.prereg.verify import verify_stage1

    if not verify_stage1(root, paths_config=paths_config, preregistration=parent)["ok"]:
        raise ValueError("stage 1 verification failed")
    record = {**existing, "stage2": {"generated_at": utc_now_iso(), "ddagent_git_commit": git(root, "rev-parse", "HEAD"),
                                     "code": code_snapshot(root), **protocol_snapshot(root)}}
    if new_version is not None:
        from ddagent.ids import validate_run_id

        if "stage2" not in existing:
            raise ValueError("versioned repair requires an existing stage 2 parent")
        runs = supersedes_runs or []
        for run_id in runs:
            validate_run_id(run_id)
        if len(runs) != len(set(runs)):
            raise ValueError("duplicate superseded run")
        record.update(version=new_version, revision={"parent_path": relative,
            "parent_sha256": sha256_file(parent), "reason": reason.strip(),
            "result_disposition": "invalidated_requires_rerun", "supersedes_runs": runs,
            "scope": "all results bound to parent registration; listed runs are known at repair time"})
        check_parent(root, record)
    publish_files({target: json_bytes(record)})
    return record
