"""Two-stage preregistration in temporary synthetic Git repositories only."""

import json
from pathlib import Path

import pytest


def commit(project):
    import subprocess

    subprocess.run(["git", "-C", str(project), "add", "."], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(project), "-c", "user.name=Synthetic", "-c",
                    "user.email=synthetic@example.invalid", "commit", "-m", "synthetic freeze"],
                   capture_output=True, check=True)


def test_two_stages_missing_gate_and_sanitized_protocol(synthetic_project):
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.verify import verify

    root = synthetic_project
    assert verify(root)["ok"] is False
    first = freeze(root, stage=1)
    assert first["stage1"]["seeds"] == {"split_seed": 20261123, "sample_seed": 20261124,
                                         "order_seed": 20261126, "bootstrap_seed": 20261127}
    assert first["stage1"]["rules"]["answer_retries"] == 2
    assert verify(root)["ok"] is False
    commit(root)
    both = freeze(root, stage=2)
    assert first["stage1"] == both["stage1"]
    assert verify(root)["ok"] is True
    content = json.dumps(both)
    assert "synthetic-secret" not in content and "user:" not in content and "hidden" not in content
    assert both["stage2"]["llm_protocol"]["base_url_host"] == "example.invalid"
    commit(root)
    assert verify(root)["ok"] is True  # The freeze commit itself is allowed.
    with pytest.raises(ValueError, match="Q-006"):
        freeze(root, stage=2)


@pytest.mark.parametrize("name", ["src/synthetic.py", "prompts/runtime/synthetic.md", "configs/tool_contracts.json",
                                  "configs/tool_whitelist.json", "configs/exp_plan_1126.yaml", "configs/event_split.json"])
def test_mutation_invalidates_verify(synthetic_project, name):
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.verify import verify

    root = synthetic_project
    freeze(root, stage=1)
    commit(root)
    freeze(root, stage=2)
    target = root / name
    target.write_text(target.read_text(encoding="utf-8") + "\nchanged", encoding="utf-8")
    result = verify(root)
    assert result["ok"] is False
    assert any(not check["ok"] for check in result["checks"])


def test_docs_only_warn_protocol_changes_fail(synthetic_project):
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.verify import verify

    root = synthetic_project
    freeze(root, stage=1)
    commit(root)
    freeze(root, stage=2)
    (root / "docs/04_eval_spec.md").write_text("changed documentation\n", encoding="utf-8")
    assert verify(root)["ok"] is True
    assert verify(root)["warnings"]
    path = root / "configs/llm.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("max_tokens: 4096", "max_tokens: 8192"), encoding="utf-8")
    assert verify(root)["ok"] is False


def test_dirty_tree_missing_file_and_stage1_immutability(synthetic_project):
    from ddagent.prereg.freeze import freeze

    root = synthetic_project
    freeze(root, stage=1)
    registration = root / "configs/preregistration.json"
    before = registration.read_bytes()
    with pytest.raises(ValueError, match="clean"):
        freeze(root, stage=2)
    assert registration.read_bytes() == before
    with pytest.raises(ValueError, match="stage 1"):
        freeze(root, stage=1)
    commit(root)
    (root / "configs/llm.yaml").unlink()
    with pytest.raises((OSError, ValueError)):
        freeze(root, stage=2)
    assert registration.read_bytes() == before


def test_failed_stage1_publication_rolls_back_everything(synthetic_project, monkeypatch):
    from ddagent.contracts import export
    from ddagent.prereg.freeze import freeze

    root = synthetic_project
    replace = export.os.replace

    def fail_registration(src, dst):
        if Path(dst).name == "preregistration.json":
            raise OSError("synthetic publication failure")
        replace(src, dst)

    monkeypatch.setattr(export.os, "replace", fail_registration)
    with pytest.raises(OSError, match="publication"):
        freeze(root, stage=1)
    assert not (root / "configs/preregistration.json").exists()
    public = root.parent / "public_tasks/test"
    assert not list(public.glob("*.json"))


def test_split_event_membership_and_complete_holdout_validated(synthetic_project):
    from ddagent.prereg.freeze import freeze

    split_path = synthetic_project / "configs/event_split.json"
    split = json.loads(split_path.read_text(encoding="utf-8"))
    split["test_events"] = ["synthetic_wrong_event"]
    split_path.write_text(json.dumps(split), encoding="utf-8")
    with pytest.raises(ValueError, match="split"):
        freeze(synthetic_project, stage=1)


@pytest.mark.parametrize("config,field,value", [
    ("llm", "max_llm_turns", 99), ("gateway", "session_deadline_s", 900),
    ("gateway", "answer_retries", 3),
])
def test_stage2_rejects_budgets_conflicting_with_stage1(synthetic_project, config, field, value):
    import yaml

    from ddagent.prereg.freeze import freeze

    root = synthetic_project
    freeze(root, stage=1)
    commit(root)
    registration = (root / "configs/preregistration.json").read_bytes()
    path = root / f"configs/{config}.yaml"
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    (content if config == "llm" else content["budgets"])[field] = value
    path.write_text(yaml.safe_dump(content), encoding="utf-8")
    with pytest.raises(ValueError, match="budget"):
        freeze(root, stage=2)
    assert registration == (root / "configs/preregistration.json").read_bytes()


def test_verify_rejects_nonprotocol_turn_budget_mutation(synthetic_project):
    from ddagent.prereg.freeze import freeze
    from ddagent.prereg.verify import verify

    root = synthetic_project
    freeze(root, stage=1)
    commit(root)
    freeze(root, stage=2)
    path = root / "configs/llm.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("max_llm_turns: 25", "max_llm_turns: 99"), encoding="utf-8")
    assert verify(root)["ok"] is False
