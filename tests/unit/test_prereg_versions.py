"""Q006 repairs use new files in temporary fabricated Git projects only."""

from pathlib import Path

import pytest
import yaml
from test_prereg import commit

from ddagent.data.io import json_bytes, read_json
from ddagent.hashing import sha256_file_uncached
from ddagent.prereg.freeze import freeze
from ddagent.prereg.verify import verify


def baseline(root):
    freeze(root, stage=1)
    commit(root)
    freeze(root, stage=2)
    commit(root)


def repair(root):
    (root / "src/synthetic.py").write_text("SYNTHETIC = 'repaired'\n", encoding="utf-8")
    plan = root / "configs/exp_plan_1126.yaml"
    plan.write_text("exp_id: synthetic\ntask_list: configs/preregistration.v2.json#test_task_ids\n", encoding="utf-8")
    commit(root)


def test_revision_audit_old_bytes_and_results_preserved(synthetic_project):
    root = synthetic_project
    baseline(root)
    old = root / "configs/preregistration.json"
    before = old.read_bytes()
    result = root / "old-result.json"
    result.write_bytes(b'{"fabricated":"unchanged old result"}\n')
    result_bytes = result.read_bytes()
    repair(root)
    revised = freeze(root, stage=2, new_version="v2", reason="synthetic repair", supersedes_runs=["old-G1-rep1"])
    selected = "configs/preregistration.v2.json"
    assert revised["stage1"] == read_json(old)["stage1"]
    assert revised["revision"]["parent_sha256"] == sha256_file_uncached(old)
    assert revised["revision"]["result_disposition"] == "invalidated_requires_rerun"
    assert old.read_bytes() == before and result.read_bytes() == result_bytes
    assert verify(root, preregistration=selected)["ok"]
    assert not verify(root)["ok"]  # Old protocol/code remains invalid.
    with pytest.raises(ValueError, match="already exists"):
        freeze(root, stage=2, new_version="v2", reason="never overwrite")
    # The new version can in turn be a committed parent.
    commit(root)
    (root / "src/synthetic.py").write_text("SYNTHETIC = 'third'\n", encoding="utf-8")
    plan = root / "configs/exp_plan_1126.yaml"
    plan.write_text(plan.read_text(encoding="utf-8").replace("v2.json", "v3.json"), encoding="utf-8")
    commit(root)
    freeze(root, stage=2, new_version="v3", parent_preregistration=selected, reason="third synthetic revision")
    assert verify(root, preregistration="configs/preregistration.v3.json")["ok"]


def test_failed_publish_retry_and_changed_stage1_refused(synthetic_project, monkeypatch):
    from ddagent.contracts import export

    root = synthetic_project
    baseline(root)
    old = root / "configs/preregistration.json"
    before = old.read_bytes()
    repair(root)
    replace = export.os.replace
    def fail(src, dst):
        if Path(dst).name == "preregistration.v2.json":
            raise OSError("synthetic publication failure")
        replace(src, dst)
    with monkeypatch.context() as scoped:
        scoped.setattr(export.os, "replace", fail)
        with pytest.raises(OSError):
            freeze(root, stage=2, new_version="v2", reason="synthetic repair")
    target = root / "configs/preregistration.v2.json"
    assert not target.exists() and old.read_bytes() == before
    freeze(root, stage=2, new_version="v2", reason="retry after publication failure")
    assert verify(root, preregistration=target)["ok"]
    partition = root / "configs/event_split.json"
    data = read_json(partition)
    data["sample_seed"] += 1
    partition.write_bytes(json_bytes(data))
    commit(root)
    with pytest.raises(ValueError, match="stage 1"):
        freeze(root, stage=2, new_version="v3", parent_preregistration=target, reason="must refuse")


def test_plan_cannot_silently_select_old_registration(synthetic_project):
    from ddagent.experiments.plan import prepare

    root = synthetic_project
    baseline(root)
    repair(root)
    source = Path(__file__).resolve().parents[2] / "configs/exp_plan_1126.example.yaml"
    plan_file = root / "configs/exp_plan_1126.yaml"
    plan_file.write_bytes(source.read_bytes())  # Still explicitly chooses legacy.
    commit(root)
    freeze(root, stage=2, new_version="v2", reason="synthetic repair")
    with pytest.raises(ValueError, match="task_list"):
        prepare(root, plan_file, preregistration="configs/preregistration.v2.json")
    # Even matching question IDs cannot make a changed plan pass its byte hash.
    plan = yaml.safe_load(plan_file.read_text(encoding="utf-8"))
    plan["task_list"] = "configs/preregistration.v2.json#test_task_ids"
    plan_file.write_text(yaml.safe_dump(plan), encoding="utf-8")
    with pytest.raises(ValueError, match="stage 1 and stage 2"):
        prepare(root, plan_file, preregistration="configs/preregistration.v2.json")


def test_new_plan_explicit_binding_and_same_stat_byte_tamper(synthetic_project):
    import os

    from ddagent.experiments.plan import prepare

    root = synthetic_project
    baseline(root)
    repair(root)
    file = root / "configs/exp_plan_1126.yaml"
    source = Path(__file__).resolve().parents[2] / "configs/exp_plan_1126.example.yaml"
    file.write_text(source.read_text(encoding="utf-8").replace("configs/preregistration.json#", "configs/preregistration.v2.json#"), encoding="utf-8")
    commit(root)
    freeze(root, stage=2, new_version="v2", reason="synthetic repaired plan")
    manifest = prepare(root, file, preregistration="configs/preregistration.v2.json")
    assert manifest["preregistration"]["version"] == "v2"
    assert manifest["preregistration"]["sha256"] == sha256_file_uncached(root / "configs/preregistration.v2.json")
    code = root / "src/synthetic.py"
    saved = code.stat()
    code.write_bytes(code.read_bytes().replace(b"repaired", b"tampered"))
    os.utime(code, ns=(saved.st_atime_ns, saved.st_mtime_ns))
    assert not verify(root, preregistration="configs/preregistration.v2.json")["ok"]
