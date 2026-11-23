"""Real CLI subprocesses, always with temporary synthetic project/config roots."""

import json
import subprocess
import sys


def run(root, *args):
    return subprocess.run([sys.executable, "-m", "ddagent", *args], cwd=root, capture_output=True,
                          text=True, encoding="utf-8", timeout=90)


def test_data_cli_successes_and_45_event_gate(synthetic_project):
    root = synthetic_project
    assert run(root, "data", "build-public-root").returncode == 0
    inventory = run(root, "data", "inventory")
    assert inventory.returncode == 1
    assert "45" in inventory.stderr and "Compute this" not in inventory.stdout + inventory.stderr
    assert run(root, "data", "split").returncode == 1
    # Manufacture 45 independent events only from the generated six synthetic samples.
    import yaml

    paths = yaml.safe_load((root / "configs/paths.yaml").read_text(encoding="utf-8"))
    from pathlib import Path

    tasks = Path(paths["data_full"]) / "tasks"
    template = json.loads(next(tasks.glob("*.json")).read_text(encoding="utf-8"))[0]
    for file in tasks.glob("*.json"):
        file.unlink()
    samples = [{**template, "sample_id": f"synthetic_event{i}_01"} for i in range(45)]
    (tasks / "t1_perception_and_assessment.json").write_text(json.dumps(samples), encoding="utf-8")
    result = run(root, "data", "inventory")
    assert result.returncode == 0, result.stderr
    from ddagent.contracts.merge import load_whitelist

    whitelist = load_whitelist(root / "configs/tool_whitelist.json")
    assert whitelist.approved_by is None
    result = run(root, "data", "split")
    assert result.returncode == 0, result.stderr
    result = run(root, "data", "public", "--split", "dev")
    assert result.returncode == 0, result.stderr
    assert "Compute this" not in result.stdout
    result = run(root, "data", "public", "--split", "test")
    assert result.returncode == 1 and "stage 1" in result.stderr
    assert not (Path(paths["public_tasks"]) / "test").exists()


def test_prereg_cli_and_missing_config(synthetic_project, tmp_path):
    from ddagent.prereg.freeze import freeze

    root = synthetic_project
    result = run(root, "prereg", "freeze", "--stage", "1")
    assert result.returncode == 0, result.stderr
    result = run(root, "prereg", "verify")
    assert result.returncode == 1 and json.loads(result.stdout)["ok"] is False
    subprocess.run(["git", "-C", str(root), "add", "."], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Synthetic", "-c", "user.email=s@example.invalid",
                    "commit", "-m", "synthetic stage1"], capture_output=True, check=True)
    result = run(root, "prereg", "freeze", "--stage", "2")
    assert result.returncode == 0, result.stderr
    result = run(root, "prereg", "verify")
    assert result.returncode == 0 and json.loads(result.stdout)["ok"] is True
    result = run(tmp_path, "data", "inventory")
    assert result.returncode == 1 and "Traceback" not in result.stderr
    assert callable(freeze)
