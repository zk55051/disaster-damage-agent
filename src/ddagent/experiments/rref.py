"""Pinned official runner subprocess; model secrets remain environment-only."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from ddagent.config import LLMConfig, load_llm
from ddagent.data.io import json_bytes, read_json
from ddagent.data.task_identity import native_task_id
from ddagent.eval.runtime import DORA_ROOT, child_environment, source_provenance
from ddagent.hashing import sha256_file_uncached
from ddagent.ids import validate_run_id
from ddagent.ledger import store as disk
from ddagent.prereg.selection import identity, select
from ddagent.prereg.snapshot import project_paths
from ddagent.prereg.verify import verify
from ddagent.schemas.public_task import PublicTask


def model_config(llm: LLMConfig, name: str) -> dict:
    validate_run_id(name)
    endpoint = urlsplit(llm.base_url)
    if endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
        raise ValueError("R-ref endpoint must not contain credentials or query secrets")
    if llm.provider not in {"openai", "openai_compatible"}:
        raise ValueError("R-ref requires the common OpenAI-compatible model")
    if set(llm.extra_body) & {"temperature", "max_tokens"}:
        raise ValueError("extra_body cannot override shared generation controls")
    return {"name": name, "provider": "openai", "base_url": llm.base_url,
            "model": llm.model, "api_key_env": llm.api_key_env,
            "generate_args": {**llm.extra_body, "temperature": llm.temperature, "max_tokens": llm.max_tokens},
            "agent": {"recursion_limit": 50, "request_timeout_s": 120, "question_timeout_s": 720}}


def runner_command(model: Path, tasks: list[str], ids: list[str], output: Path, run_id: str, *, resume=False) -> list[str]:
    command = [sys.executable, "-B", str(DORA_ROOT / "scripts/run_benchmark.py"), "--model", str(model),
        "--mode", "ap", "--tasks", *tasks, "--question-ids", *ids, "--workers", "1",
        "--output-dir", str(output), "--run-name", run_id]
    return command + (["--resume"] if resume else [])


def run_rref(root: Path, split: str, *, exp_id="exp1126", paths_config="configs/paths.yaml",
             llm_config="configs/llm.yaml", preregistration=None, resume=False, process=subprocess.run,
             evaluate=True) -> dict:
    root = root.resolve()
    validate_run_id(exp_id)
    if split not in {"dev", "test"}:
        raise ValueError("invalid R-ref split")
    provenance = source_provenance()
    paths = project_paths(root, paths_config)
    binding = None
    if split == "test":
        selected = select(root, paths.preregistration, preregistration)
        if not verify(root, paths_config=paths_config, preregistration=selected)["ok"]:
            raise ValueError("R-ref test requires both preregistration stages")
        binding = identity(root, selected)
        if process is subprocess.run:
            raise ValueError("formal R-ref launch paused for Q-008: pinned runner retry parity unresolved")
    partition = read_json(paths.event_split)
    ids = partition[f"{split}_task_ids"]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("invalid R-ref question selection")
    source_ids: dict[str, list[str]] = {}
    for qid in ids:
        public = PublicTask.model_validate(read_json(disk.child(paths.public_tasks, split, qid + ".json")))
        if public.task_id != qid or public.split != split:
            raise ValueError("R-ref public identity mismatch")
        code = public.task_category_code.lower()
        source_ids.setdefault(code, []).append(native_task_id(qid, public.sample_id, code))
    config_path = Path(llm_config)
    llm = load_llm(config_path if config_path.is_absolute() else root / config_path)
    run_id = exp_id + "-RREF"
    model = model_config(llm, run_id)
    output = disk.child(paths.runs_root, run_id)
    receipt_file = paths.artifacts / f"rref_{run_id}.json"
    if output.exists() and not resume:
        raise ValueError("R-ref directory exists; explicit resume required")
    if resume:
        old = read_json(receipt_file)
        if old["preregistration"] != binding or old["task_ids"] != ids or old["model"] != model:
            raise ValueError("R-ref resume selection/model differs")
        if old.get("source_question_ids", source_ids) != source_ids:
            raise ValueError("R-ref resume source identity differs")
    key = os.environ.get(llm.api_key_env)
    if not key:
        raise ValueError("missing common LLM key")
    env = child_environment(paths.data_full)
    env.update(DORA_SUMMARIZE_MODEL=llm.model, DORA_SUMMARIZE_BASE_URL=llm.base_url, DORA_SUMMARIZE_API_KEY=key)
    paths.artifacts.mkdir(parents=True, exist_ok=True)
    receipt = {"run_id": run_id, "split": split, "task_ids": ids, "preregistration": binding,
        "source_question_ids": source_ids,
        "model": model, "provenance": provenance, "status": "prepared",
        "retry_parity": "unverified: pinned DORA build_chat_model does not expose max_retries (Q-008)",
        "timing_comparable_to_gateway": False}
    disk.write_json(receipt_file, receipt)
    # Upstream L94 refuses any existing run directory on a first run. Keep the
    # model outside that directory until the official runner has created it.
    with tempfile.TemporaryDirectory(prefix="rref_model_", dir=paths.artifacts) as temporary:
        model_file = Path(temporary) / "model.json"
        model_file.write_bytes(json_bytes(model))
        # The upstream --question-ids filter applies to every selected dimension.
        # Invoke one source at a time so an ID wanted in t1 cannot include an
        # unrequested same-native-ID t2 question. Later sources extend the same
        # owned run with upstream's --resume; they do not re-run earlier sources.
        for number, (code, native_ids) in enumerate(sorted(source_ids.items())):
            command = runner_command(model_file, [code], native_ids, paths.runs_root, run_id,
                                     resume=resume or number > 0)
            try:
                completed = process(command, cwd=root, env=env, capture_output=True,
                                    timeout=900 * len(native_ids) + 300)
            except (OSError, subprocess.TimeoutExpired):
                receipt["status"] = "runner_failed"
                disk.write_json(receipt_file, receipt)
                raise ValueError("R-ref runner failed; original output retained") from None
            if completed.returncode or not output.is_dir():
                receipt["status"] = "runner_failed"
                disk.write_json(receipt_file, receipt)
                raise ValueError("R-ref runner failed; inspect dependencies and retained output")
    disk.write_json(output / "model.json", model)
    if binding:
        disk.write_json(output / "preregistration_binding.json", binding)
    receipt.update(status="runner_completed", model_sha256=sha256_file_uncached(output / "model.json"))
    disk.write_json(receipt_file, receipt)
    if evaluate:
        common = ["--paths-config", str(Path(paths_config).resolve() if Path(paths_config).is_absolute() else root / paths_config)]
        if binding:
            common += ["--preregistration", binding["path"]]
        calls = [["convert", "--split", split, "--source", "rref", "--rref-dir", str(output)],
                 ["official", "--variant", "raw"], ["official", "--variant", "resolved"], ["strict"]]
        for args in calls:
            result = process([sys.executable, "-B", "-m", "ddagent", "eval", *args, "--run-id", run_id, *common],
                             cwd=root, env=env, capture_output=True, timeout=900)
            if result.returncode:
                raise ValueError("R-ref evaluation failed; retained runner output")
        receipt["status"] = "evaluated"
        disk.write_json(receipt_file, receipt)
    return receipt
