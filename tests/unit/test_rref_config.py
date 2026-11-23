"""Pinned DORA argument/config shapes with fake child processes only."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from ddagent.config import load_llm
from ddagent.data.io import read_json
from ddagent.experiments.rref import model_config, run_rref, runner_command

ROOT = Path(__file__).resolve().parents[2]


def test_dora_model_fields_and_nargs_command():
    config = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={"base_url": "http://127.0.0.1:9/v1", "model": "fabricated"})
    model = model_config(config, "synthetic-RREF")
    assert model["provider"] == "openai" and model["api_key_env"] == config.api_key_env
    assert model["generate_args"] == {"temperature": .1, "max_tokens": 4096}
    assert model["agent"] == {"recursion_limit": 50, "request_timeout_s": 120, "question_timeout_s": 720}
    args = runner_command(Path("model.json"), ["t1", "t3"], ["fake1_task0", "fake2_task0"], Path("out"), "synthetic-RREF")
    assert args[args.index("--tasks") + 1:args.index("--question-ids")] == ["t1", "t3"]
    assert args[args.index("--question-ids") + 1:args.index("--workers")] == ["fake1_task0", "fake2_task0"]
    assert "--resume" not in args and args[args.index("--mode") + 1] == "ap"
    assert "max_retries" not in model["generate_args"]  # DORA would forward it as request body.


def test_fake_process_first_run_no_precreated_output_and_evaluation_subprocesses(gateway_case, tmp_path, monkeypatch):
    c = gateway_case
    root = tmp_path
    paths_file = c.config.paths_config
    ids = ["synthetic_0_task0", "synthetic_1_task0"]
    c.paths.event_split.write_text(json.dumps({"dev_task_ids": ids}), encoding="utf-8")
    llm = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={"base_url": "http://127.0.0.1:9/v1", "model": "fabricated", "api_key_env": "SYNTHETIC_RREF_KEY"})
    config = root / "llm.yaml"
    config.write_text(yaml.safe_dump(llm.model_dump(mode="json")), encoding="utf-8")
    monkeypatch.setenv("SYNTHETIC_RREF_KEY", "fabricated-key-not-written")
    calls = []
    output = c.paths.runs_root / "synthetic-RREF"
    def fake(command, **kwargs):
        calls.append(command)
        assert kwargs["env"]["DORA_DATA"] == str(c.paths.data_full)
        assert kwargs["env"]["DORA_SUMMARIZE_MODEL"] == llm.model
        assert kwargs["env"]["PYTHONDONTWRITEBYTECODE"] == "1"
        if "--model" in command:
            assert not output.exists()
            model_file = Path(command[command.index("--model") + 1])
            assert read_json(model_file)["agent"]["question_timeout_s"] == 720
            assert not model_file.is_relative_to(output)
            output.mkdir()
        return SimpleNamespace(returncode=0)
    result = run_rref(root, "dev", exp_id="synthetic", paths_config=paths_file, llm_config=config, process=fake)
    assert result["status"] == "evaluated" and len(calls) == 5
    assert [command[command.index("eval") + 1] for command in calls[1:]] == ["convert", "official", "official", "strict"]
    assert (output / "model.json").is_file()
    assert "fabricated-key-not-written" not in (c.paths.artifacts / "rref_synthetic-RREF.json").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="exists"):
        run_rref(root, "dev", exp_id="synthetic", paths_config=paths_file, llm_config=config, process=fake)


def test_credentials_in_url_refused():
    llm = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={"base_url": "https://user:secret@example.invalid/v1"})
    with pytest.raises(ValueError, match="credentials"):
        model_config(llm, "synthetic-RREF")


def test_rref_partitions_scoped_ids_before_native_filter(gateway_case, tmp_path, monkeypatch):
    from ddagent.data.io import json_bytes
    from ddagent.data.task_identity import project_task_id

    c = gateway_case
    original = read_json(c.paths.public_tasks / "dev/synthetic_0_task0.json")
    sid = original["sample_id"]
    ids = [project_task_id(code, sid, 0) for code in ("t1", "t2")]
    for code, identifier in zip(("t1", "t2"), ids, strict=True):
        row = {**original, "task_id": identifier, "task_category_code": code.upper(),
               "task_category": "Synthetic " + code}
        (c.paths.public_tasks / "dev" / (identifier + ".json")).write_bytes(json_bytes(row))
    c.paths.event_split.write_bytes(json_bytes({"dev_task_ids": ids}))
    llm = load_llm(ROOT / "configs/llm.example.yaml").model_copy(update={
        "base_url": "http://127.0.0.1:9/v1", "model": "fabricated", "api_key_env": "SYNTHETIC_RREF_KEY"})
    config = tmp_path / "llm.yaml"
    config.write_text(yaml.safe_dump(llm.model_dump(mode="json")), encoding="utf-8")
    monkeypatch.setenv("SYNTHETIC_RREF_KEY", "fabricated-key-not-written")
    calls = []
    output = c.paths.runs_root / "scoped-RREF"

    def fake(command, **kwargs):
        code = command[command.index("--tasks") + 1:command.index("--question-ids")]
        native = command[command.index("--question-ids") + 1:command.index("--workers")]
        assert code == [["t1"], ["t2"]][len(calls)]
        assert native == [sid + "_task0"]
        assert ("--resume" in command) is bool(calls)
        if not calls:
            assert not output.exists()
            output.mkdir()
        calls.append(command)
        return SimpleNamespace(returncode=0)

    result = run_rref(tmp_path, "dev", exp_id="scoped", paths_config=c.config.paths_config,
                      llm_config=config, process=fake, evaluate=False)
    assert len(calls) == 2 and result["status"] == "runner_completed"
    assert result["task_ids"] == ids
    assert result["source_question_ids"] == {"t1": [sid + "_task0"], "t2": [sid + "_task0"]}


def test_formal_real_runner_paused_only_for_retry_parity(synthetic_project):
    from ddagent.prereg.freeze import freeze
    from tests.unit.test_prereg import commit

    root = synthetic_project
    freeze(root, stage=1)
    commit(root)
    freeze(root, stage=2)
    # The real process is refused before any official runner/model/API launch.
    with pytest.raises(ValueError, match="Q-008"):
        run_rref(root, "test")
