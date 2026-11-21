"""Exercise actual module entry points through the current project interpreter."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# Independent specification-derived inventory; no implementation mapping imported.
PLACEHOLDERS = {
    "T02": ["contracts export"],
    "T03": [
        "data inventory",
        "data split",
        "data public",
        "data build-public-root",
        "prereg freeze",
        "prereg verify",
    ],
    "T04": ["eval np001", "eval selftest"],
    "T06": ["smoke perception", "dora patch-status"],
    "T07": ["gateway serve"],
    "T12": ["admin new-session", "admin close", "prompt render", "run local"],
    "T13": ["run g0", "run rgold"],
    "T14": ["eval convert", "eval official", "eval strict"],
    "T15": ["run rref", "exp run", "exp report"],
    "T16": ["agentarts probe-message", "run agentarts"],
    "T17": ["faults run"],
    "T18": ["gateway check-public", "runs pack"],
}


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "ddagent", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
        check=False,
    )


def test_help():
    result = run_cli("--help")
    assert result.returncode == 0
    assert "建筑损毁核查智能体" in result.stdout
    for name in (
        "doctor",
        "schemas",
        "contracts",
        "data",
        "prereg",
        "eval",
        "smoke",
        "dora",
        "gateway",
        "admin",
        "prompt",
        "run",
        "exp",
        "agentarts",
        "faults",
        "runs",
    ):
        assert name in result.stdout


def test_doctor_json():
    result = run_cli("doctor", "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert set(report) == {"ok", "checks", "warnings"}
    assert isinstance(report["ok"], bool)
    assert isinstance(report["warnings"], list)
    assert {check["name"] for check in report["checks"]} == {
        "python",
        "repository",
        "packages",
        "dora",
        "torch",
        "nvml",
        "paths",
    }


def test_schemas_export(tmp_path):
    target = tmp_path / "schemas"
    result = run_cli("schemas", "export", str(target))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "exported 13 schemas"
    expected = {
        "PublicTask", "InputRef", "Session", "InputRecord", "Artifact", "GuardEvent", "ErrorObject",
        "ToolCallRecord", "Observation", "SubmitRecord", "ReplayRecord", "EnvSnapshot", "RunIndexLine",
    }
    assert {p.name for p in target.iterdir()} == {f"{name}.schema.json" for name in expected}
    for name in expected:
        schema = json.loads((target / f"{name}.schema.json").read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["$id"] == f"ddagent/{name}/1.0"
        assert schema["type"] == "object" and schema["additionalProperties"] is False


def test_schemas_export_requires_directory():
    result = run_cli("schemas", "export")
    assert result.returncode == 2
    assert "required" in result.stderr and "dir" in result.stderr


def test_schemas_export_reports_io_error(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a directory", encoding="utf-8")
    result = run_cli("schemas", "export", str(blocked))
    assert result.returncode == 1
    assert "schema export failed:" in result.stderr


@pytest.mark.parametrize(
    ("task", "command"), [(task, cmd) for task, cmds in PLACEHOLDERS.items() for cmd in cmds]
)
def test_all_unimplemented_commands(task, command):
    result = run_cli(*command.split())
    assert result.returncode == 2, result.stderr
    assert result.stdout.strip() == f"not implemented yet ({task})"


def test_documented_options_reach_placeholder():
    result = run_cli(
        "run", "local", "--group", "G2", "--split", "dev", "--run-id", "synthetic", "--limit", "1"
    )
    assert result.returncode == 2
    assert result.stdout.strip() == "not implemented yet (T12)"


def test_unknown_command_is_rejected():
    result = run_cli("unknown")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr
