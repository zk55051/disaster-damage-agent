"""Offline synthetic diagnostics covering all three blocking conditions."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from ddagent import cli, doctor


@pytest.fixture
def synthetic_repo(tmp_path, monkeypatch):
    (tmp_path / "third_party/DORA").mkdir(parents=True)
    (tmp_path / "third_party/DORA/.git").touch()
    (tmp_path / "third_party/DORA/requirements.txt").write_text("pydantic==2.12.5\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["pydantic==2.12.5"]\n', encoding="utf-8"
    )
    (tmp_path / "configs").mkdir()

    def git(root, *args):
        if args[0] == "status":
            return ""
        return doctor.EXPECTED_DORA_COMMIT if root.name == "DORA" else "synthetic-commit"

    monkeypatch.setattr(doctor, "_git", git)
    monkeypatch.setattr(doctor, "_version", lambda name: "2.12.5" if name == "pydantic" else None)
    monkeypatch.setattr(doctor, "_probe", lambda kind: {"error": "ModuleNotFoundError"})
    return tmp_path


def test_optional_absences_warn_but_do_not_fail(synthetic_repo):
    report = doctor.collect_diagnostics(synthetic_repo)
    assert report["ok"] is True
    assert any("Torch not installed" in warning for warning in report["warnings"])
    assert any("NVML unavailable" in warning for warning in report["warnings"])
    assert any("DORA import unavailable" in warning for warning in report["warnings"])


def test_wrong_dora_commit_fails(synthetic_repo, monkeypatch):
    monkeypatch.setattr(doctor, "_git", lambda *args: "wrong-commit")
    assert doctor.collect_diagnostics(synthetic_repo)["ok"] is False


def test_modified_dora_worktree_warns(synthetic_repo, monkeypatch):
    original = doctor._git

    def dirty(root, *args):
        if root.name == "DORA" and args[0] == "status":
            return " M synthetic.py"
        return original(root, *args)

    monkeypatch.setattr(doctor, "_git", dirty)
    report = doctor.collect_diagnostics(synthetic_repo)
    assert any("DORA worktree differs" in warning for warning in report["warnings"])


def test_missing_dora_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "_probe", lambda kind: {"error": "ModuleNotFoundError"})
    report = doctor.collect_diagnostics(tmp_path)
    assert report["ok"] is False
    assert next(check for check in report["checks"] if check["name"] == "dora")["exists"] is False


def test_lock_mismatch_fails(synthetic_repo, monkeypatch):
    monkeypatch.setattr(doctor, "_version", lambda name: "0.0.0" if name == "pydantic" else None)
    report = doctor.collect_diagnostics(synthetic_repo)
    assert report["ok"] is False
    packages = next(check for check in report["checks"] if check["name"] == "packages")
    assert packages["mismatches"] == [{"package": "pydantic", "installed": "0.0.0", "expected": "2.12.5"}]


def test_paths_check_uses_existence_only_and_rejects_public_tasks(synthetic_repo, monkeypatch):
    paths = {
        name: f"synthetic/{name}"
        for name in (
            "data_full",
            "data_public",
            "gold_root",
            "public_tasks",
            "runs_root",
            "cache_root",
            "bridge_tmp",
            "eval_root",
            "artifacts",
            "event_split",
            "preregistration",
        )
    }
    config = synthetic_repo / "configs/paths.yaml"
    config.write_text(yaml.safe_dump(paths), encoding="utf-8")
    public_tasks = synthetic_repo / paths["data_public"] / "tasks"
    public_tasks.mkdir(parents=True)
    real_open = Path.open

    def no_dataset_reads(path, *args, **kwargs):
        assert "synthetic" not in path.relative_to(synthetic_repo).parts
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", no_dataset_reads)
    report = doctor.collect_diagnostics(synthetic_repo)
    assert report["ok"] is False
    check = next(check for check in report["checks"] if check["name"] == "paths")
    assert check["public_has_tasks"] is True
    assert check["roots"]["data_public"] is True


def test_git_unavailable_returns_null(tmp_path, monkeypatch):
    def unavailable(*args, **kwargs):
        raise FileNotFoundError("git missing")

    monkeypatch.setattr(subprocess, "run", unavailable)
    assert doctor._git(tmp_path, "rev-parse", "HEAD") is None


def test_probe_ignores_foreign_stdout_and_stderr(monkeypatch):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args[0], 0, 'native output\n__DDAGENT_PROBE__{"importable": true}\n', "warning"
        )

    monkeypatch.setattr(subprocess, "run", run)
    assert doctor._probe("dora") == {"importable": True}


def test_probe_timeout_is_reported(monkeypatch):
    def run(*args, **kwargs):
        raise subprocess.TimeoutExpired("probe", 20)

    monkeypatch.setattr(subprocess, "run", run)
    assert doctor._probe("torch") == {"error": "TimeoutExpired"}


def test_doctor_exit_zero_even_when_not_ok(monkeypatch, capsys):
    monkeypatch.setattr(
        doctor, "collect_diagnostics", lambda: {"ok": False, "checks": [], "warnings": ["synthetic"]}
    )
    assert cli.main(["doctor", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is False
