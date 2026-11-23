"""Exercise actual module entry points through the current project interpreter."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
# Independent specification-derived inventory; no implementation mapping imported.
PLACEHOLDERS = {
    "T16": ["agentarts probe-message", "run agentarts"],
}


def run_cli(*args, cwd=ROOT):
    return subprocess.run(
        [sys.executable, "-m", "ddagent", *args],
        cwd=cwd,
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


def test_documented_local_options_require_configuration(tmp_path):
    result = run_cli(
        "run", "local", "--group", "G2", "--split", "dev", "--run-id", "synthetic", "--limit", "1",
        cwd=tmp_path,
    )
    assert result.returncode == 1
    assert "check configuration" in result.stderr


@pytest.mark.parametrize("pipeline", ["g0", "rgold"])
def test_t13_requires_scope_arguments(pipeline):
    result = run_cli("run", pipeline)
    assert result.returncode == 2 and "required" in result.stderr
    assert "not implemented yet" not in result.stdout


@pytest.mark.parametrize("command", ["convert", "official", "strict"])
def test_t14_requires_scope_arguments(command):
    result = run_cli("eval", command)
    assert result.returncode == 2 and "required" in result.stderr
    assert "not implemented yet" not in result.stdout


@pytest.mark.parametrize("command", [("run", "rref"), ("exp", "run"), ("exp", "report")])
def test_t15_requires_scope_arguments(command):
    result = run_cli(*command)
    assert result.returncode == 2 and "required" in result.stderr
    assert "not implemented yet" not in result.stdout


def test_t17_requires_scenario():
    result = run_cli("faults", "run")
    assert result.returncode == 2 and "--scenario" in result.stderr
    assert "not implemented yet" not in result.stdout


@pytest.mark.parametrize("command,required", [("gateway check-public", "--url"), ("runs pack", "--run-id")])
def test_t18_requires_arguments(command, required):
    result = run_cli(*command.split())
    assert result.returncode == 2 and required in result.stderr
    assert "not implemented yet" not in result.stdout


def test_t17_rejects_too_few_distinct_questions_before_running(tmp_path):
    result = run_cli("faults", "run", "--scenario", "F04", "--n", "4", "--bridge", "fake", cwd=tmp_path)
    assert result.returncode == 1 and "fault campaign failed" in result.stderr
    assert "Traceback" not in result.stderr and not list(tmp_path.rglob("session.json"))


@pytest.mark.parametrize("arguments", [
    ("run", "rref", "--split", "dev"),
    ("exp", "run", "--plan", "fabricated_missing.yaml", "--dry-run"),
    ("exp", "report", "--exp", "fabricated"),
])
def test_t15_options_require_configuration_before_execution(tmp_path, arguments):
    result = run_cli(*arguments, cwd=tmp_path)
    assert result.returncode == 1 and "experiment command failed" in result.stderr
    assert "not implemented yet" not in result.stdout and "Traceback" not in result.stderr
    assert not list(tmp_path.rglob("session.json"))


@pytest.mark.parametrize("pipeline,message", [("g0", "check configuration"), ("rgold", "R-gold failed")])
def test_t13_options_require_configuration(tmp_path, pipeline, message):
    result = run_cli("run", pipeline, "--split", "dev", "--run-id", "synthetic", cwd=tmp_path)
    assert result.returncode == 1 and message in result.stderr and "Traceback" not in result.stderr


def test_unknown_command_is_rejected():
    result = run_cli("unknown")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr


@pytest.fixture
def contracts_project(tmp_path):
    """A local source repository with 108 fabricated tools, no DORA dependencies."""
    root = tmp_path / "project"
    dora = root / "third_party/DORA"
    source = dora / "dora/tools"
    source.mkdir(parents=True)
    for server in ("analysis", "calculate", "perception", "vis", "model", "poi"):
        text = 'raise RuntimeError("never execute source")\n'
        for i in range(18):
            text += (f'@mcp.tool(name="{server}.synthetic{i}", description="Synthetic tool")\n'
                     f'def f{i}(a: float, b: float = 1.0): return a / b\n')
        (source / f"{server}.py").write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", str(dora)], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(dora), "-c", "user.name=Synthetic", "-c",
                    "user.email=synthetic@example.invalid", "commit", "--allow-empty", "-m", "synthetic"],
                   capture_output=True, check=True)
    configs = root / "configs"
    configs.mkdir()
    raw = {"version": 1, "initial_whitelist": ["calculate.synthetic0"],
           "gateway_tools": ["meta_inspect_scene", "ledger_list_artifacts", "task_submit_answer", "task_open"],
           "tools": {f"calculate.synthetic{i}": {"category": "calc", "params": {
               "a": {"kind": "number"}, "b": {"kind": "denominator"}}} for i in (0, 1)}}
    (configs / "tool_contracts.overrides.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    return root


def test_contracts_export_initial_and_repeatable(contracts_project):
    root = contracts_project
    result = run_cli("contracts", "export", cwd=root)
    assert result.returncode == 0, result.stderr
    assert "108" in result.stdout and "initial" in result.stdout
    assert "calculate.synthetic0" in result.stdout and "warning" in result.stdout.lower()
    files = [root / "configs" / name for name in ("dora_tools_schema.json", "tool_contracts.json")]
    before = [path.read_bytes() for path in files]
    data = json.loads(before[1])
    assert data["whitelist_source"] == "initial" and len(data["tools"]) == 1
    assert len(json.loads(before[0])["tools"]) == 108
    assert run_cli("contracts", "export", cwd=root).returncode == 0
    assert before == [path.read_bytes() for path in files]
    assert all(b"\r\n" not in content and content.endswith(b"\n") for content in before)


@pytest.mark.parametrize("explicit", [True, False])
def test_contracts_export_formal_whitelist(contracts_project, explicit):
    root = contracts_project
    whitelist = root / "configs" / ("explicit.json" if explicit else "tool_whitelist.json")
    whitelist.write_text(json.dumps({"tools": ["calculate.synthetic1"], "source": "synthetic inventory",
                                    "approved_by": "reviewer", "generated_at": "2026-11-21T00:00:00Z"}),
                         encoding="utf-8")
    args = ["--whitelist", str(whitelist)] if explicit else []
    result = run_cli("contracts", "export", *args, cwd=root)
    assert result.returncode == 0, result.stderr
    data = json.loads((root / "configs/tool_contracts.json").read_text(encoding="utf-8"))
    assert data["whitelist_source"] == "formal"
    assert data["whitelist"]["source"] == "synthetic inventory"
    assert set(data["tools"]) == {"calculate.synthetic1"} and data["warnings"] == []


@pytest.mark.parametrize("failure,match", [
    ("missing_whitelist", "whitelist"), ("malformed_whitelist", "whitelist"),
    ("bad_override", "unknown parameter"), ("count", "108"), ("io", "directory"),
])
def test_contracts_export_failure_preserves_existing_files(contracts_project, failure, match):
    root = contracts_project
    schema = root / "configs/dora_tools_schema.json"
    contracts = root / "configs/tool_contracts.json"
    schema.write_bytes(b"old schema\n")
    contracts.write_bytes(b"old contracts\n")
    args = []
    if failure in ("missing_whitelist", "malformed_whitelist"):
        path = root / "whitelist.json"
        args = ["--whitelist", str(path)]
        if failure == "malformed_whitelist":
            path.write_text("{bad", encoding="utf-8")
    elif failure == "bad_override":
        path = root / "configs/tool_contracts.overrides.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        data["tools"]["calculate.synthetic0"]["params"]["typo"] = {"kind": "number"}
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
    elif failure == "count":
        (root / "third_party/DORA/dora/tools/model.py").write_text("", encoding="utf-8")
    else:
        contracts.unlink()
        contracts.mkdir()
    result = run_cli("contracts", "export", *args, cwd=root)
    assert result.returncode == 1
    assert "contracts export failed:" in result.stderr and match in result.stderr.lower()
    assert "Traceback" not in result.stderr
    assert schema.read_bytes() == b"old schema\n"
    if failure != "io":
        assert contracts.read_bytes() == b"old contracts\n"
    assert not list((root / "configs").glob("*.tmp"))


@pytest.mark.parametrize("existing", [False, True])
def test_contracts_publish_rolls_back_second_replace_failure(contracts_project, monkeypatch, existing):
    import ddagent.contracts.export as exporter

    root = contracts_project
    first = root / "configs/dora_tools_schema.json"
    second = root / "configs/tool_contracts.json"
    if existing:
        first.write_bytes(b"original schema")
        second.write_bytes(b"original contracts")
    replace = exporter.os.replace

    def failing_replace(src, dst):
        if Path(dst) == second:
            raise OSError("synthetic second-file write failure")
        replace(src, dst)

    monkeypatch.setattr(exporter.os, "replace", failing_replace)
    with pytest.raises(OSError, match="second-file"):
        exporter.export_contracts(root)
    if existing:
        assert first.read_bytes() == b"original schema"
        assert second.read_bytes() == b"original contracts"
    else:
        assert not first.exists() and not second.exists()
    assert not list((root / "configs").glob("*.tmp"))


def test_contracts_publish_retries_windows_permission_error(contracts_project, monkeypatch):
    import ddagent.contracts.export as exporter

    replace = exporter.os.replace
    failures = [True]

    def transient_replace(src, dst):
        if failures:
            failures.pop()
            raise PermissionError("synthetic temporary lock")
        replace(src, dst)

    monkeypatch.setattr(exporter.os, "replace", transient_replace)
    _, bundle = exporter.export_contracts(contracts_project)
    assert len(bundle.tools) == 1
