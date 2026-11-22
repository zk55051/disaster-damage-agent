"""Itemized test-run gate. Does not import gold or read data_full/gold_root."""

from pathlib import Path

from ddagent.data.io import read_json
from ddagent.hashing import canonical_json, sha256_text
from ddagent.hashing import sha256_file_uncached as sha256_file
from ddagent.prereg.snapshot import (
    AUDIT_DOCS,
    INFRA_POLICY,
    code_snapshot,
    git,
    project_paths,
    protocol_snapshot,
)


def verify(project_root: str | Path, *, paths_config: str | Path = "configs/paths.yaml",
           require_stage2: bool = True, preregistration: str | Path | None = None) -> dict:
    return _verify(project_root, paths_config=paths_config, require_stage2=require_stage2,
                   preregistration=preregistration)


def verify_stage1(project_root: str | Path, *, paths_config="configs/paths.yaml", preregistration=None) -> dict:
    """Freeze-only selection validation; never used to authorize an Agent test run."""
    return _verify(project_root, paths_config=paths_config, require_stage2=False,
                   preregistration=preregistration, stage1_only=True)


def _verify(project_root, *, paths_config, require_stage2, preregistration=None, stage1_only=False):
    root = Path(project_root).resolve()
    checks, warnings = [], []

    def compare(name, expected, actual):
        checks.append({"name": name, "ok": expected == actual, "expected": expected, "actual": actual})

    try:
        paths = project_paths(root, paths_config)
        from ddagent.prereg.selection import check_parent, select

        record = read_json(select(root, paths.preregistration, preregistration))
        check_parent(root, record)
        first = record["stage1"]
        compare("schema_version", "1.0", record["schema_version"])
        compare("stage1_integrity", record["stage1_sha256"], sha256_text(canonical_json(first)))
        compare("test_task_ids_sha256", first["test_task_ids_sha256"], sha256_text(canonical_json(first["test_task_ids"])))
        compare("event_split_sha256", first["event_split_sha256"], sha256_file(paths.event_split))
        split = read_json(paths.event_split)
        compare("test_task_ids", first["test_task_ids"], split["test_task_ids"])
        for key in ("split_seed", "sample_seed"):
            compare(key, first["seeds"][key], split[key])
        for key, value in (("order_seed", 20261126), ("bootstrap_seed", 20261127)):
            compare(key, value, first["seeds"][key])
        compare("rules", {"net_gain_threshold": (15 * len(first["test_task_ids"]) + 99) // 100,
                          "answer_retries": 2, "session_deadline_s": 720, "max_llm_turns": 25}, first["rules"])
        compare("infra_policy", INFRA_POLICY, first["infra_policy"])
        directory = paths.public_tasks / "test"
        manifests = {p.name: sha256_file(p) for p in sorted(directory.glob("*.json"))}
        compare("public_tasks_sha256", first["public_tasks_sha256"], manifests)
        for name in AUDIT_DOCS:
            if not (root / name).is_file() or sha256_file(root / name) != first["audit_sha256"][name]:
                warnings.append(f"audit document changed: {name}; list changes in report appendix")
        second = None if stage1_only else record.get("stage2")
        if second is None:
            if require_stage2:
                compare("stage2_present", True, False)
        else:
            current = protocol_snapshot(root)
            for key in ("gateway_protocol", "llm_protocol", "gateway_sha256", "llm_sha256"):
                compare(key, second[key], current[key])
            for name in sorted(second["file_sha256"].keys() | current["file_sha256"].keys()):
                compare(name, second["file_sha256"].get(name), current["file_sha256"].get(name))
            compare("code", second["code"], code_snapshot(root))
            git(root, "merge-base", "--is-ancestor", second["ddagent_git_commit"], "HEAD")
            compare("code_commit_ancestor", True, True)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # Config errors can contain credentials or public text; never echo them.
        compare("required_inputs_valid", True, False)
    return {"ok": bool(checks) and all(c["ok"] for c in checks), "checks": checks, "warnings": warnings}
