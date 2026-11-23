"""Official evaluator subprocess, per-question parser and benchmark records (04 §3/4)."""

import copy
import math
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ddagent.data.dora_compat import TASKS
from ddagent.data.io import json_bytes, publish_files, read_json
from ddagent.data.task_identity import native_task_id, project_task_id, select_task_records
from ddagent.eval.gold_filter import canonical_task_ids
from ddagent.eval.runtime import DORA_ROOT, child_environment, source_provenance
from ddagent.hashing import canonical_json
from ddagent.timeutil import utc_now_iso

TRAJECTORY_METRICS = ("t_any", "t_ord", "t_em", "par_acc", "eff")


@dataclass(frozen=True)
class TaskScore:
    task_score: float | None
    field_scores: dict[str, float]
    t_any: float
    t_ord: float
    t_em: float
    par_acc: float
    eff: float


def _score(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("invalid official per-question score")
    return float(value)


def _parse_results(result: dict) -> dict[str, TaskScore]:
    if not isinstance(result, dict) or not isinstance(result.get("full"), dict):
        raise ValueError("official output requires full dimension results")
    parsed = {}
    for dim, dimension in result["full"].items():
        if dim not in TASKS or not isinstance(dimension, dict) or not isinstance(dimension.get("tasks"), list):
            raise ValueError("invalid official dimension results")
        for row in dimension["tasks"]:
            if (not isinstance(row, dict) or not isinstance(row.get("sample_id"), str) or not row["sample_id"]
                    or type(row.get("task_idx")) is not int or row["task_idx"] < 0):
                raise ValueError("invalid official question mapping")
            qid = project_task_id(dim, row['sample_id'], row['task_idx'])
            if qid in parsed:
                raise ValueError("duplicate official question mapping")
            if not {"task_score", "field_scores", *TRAJECTORY_METRICS} <= row.keys():
                raise ValueError("missing official per-question score fields")
            fields = row["field_scores"]
            if not isinstance(fields, dict) or any(not isinstance(k, str) for k in fields):
                raise ValueError("invalid official field scores")
            parsed[qid] = TaskScore(
                task_score=None if row["task_score"] is None else _score(row["task_score"]),
                field_scores={k: _score(v) for k, v in fields.items()},
                **{k: _score(row[k]) for k in TRAJECTORY_METRICS})
    return parsed


def parse_official(out_json: str | Path, task_ids: Iterable[str]) -> dict[str, TaskScore]:
    ids = canonical_task_ids(task_ids)
    parsed = _parse_results(read_json(Path(out_json)))
    try:
        return select_task_records(parsed, ids)
    except ValueError as exc:
        raise ValueError("official output is missing or has ambiguous requested questions") from exc


def run_official(run_dir: str | Path | None, tasks_dir: str | Path, out_json: str | Path,
                 sanity: bool = False) -> dict:
    """Run the real script with default tolerances and publish only fresh valid output.

    Sanity ignores run_dir: upstream makes --sanity and --run mutually exclusive.
    Captured child output is never embedded in exceptions (it may contain paths).
    A failed invocation preserves any previous output and raises, never reads it.
    """
    provenance = source_provenance()
    tasks = Path(tasks_dir).resolve(strict=True)
    if not tasks.is_dir():
        raise ValueError("official tasks directory is missing")
    run = None if sanity else Path(run_dir).resolve(strict=True) if run_dir is not None else None
    if not sanity and (run is None or not run.is_dir()):
        raise ValueError("official run directory is required")
    output = Path(out_json).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="official_", dir=output.parent) as temporary:
        staged = Path(temporary) / "eval.json"
        command = [sys.executable, "-B", str(DORA_ROOT / "scripts/evaluate.py")]
        command += ["--sanity"] if sanity else ["--run", str(run)]
        command += ["--tasks-dir", str(tasks), "--output", str(staged)]
        try:
            completed = subprocess.run(command, env=child_environment(tasks.parent), cwd=temporary,
                                       capture_output=True, text=True, encoding="utf-8", timeout=900)
        except subprocess.TimeoutExpired:
            raise ValueError("official evaluation timed out; no output published") from None
        if completed.returncode != 0:
            raise ValueError("official evaluation subprocess failed; no output published")
        if not staged.is_file():
            raise ValueError("official evaluation did not produce fresh output")
        result = read_json(staged)
        if not _parse_results(result):
            raise ValueError("official evaluation produced no per-question results")
        provenance.update(generated_at=utc_now_iso(), sanity=sanity, default_tolerances=True)
        documents = {output: staged.read_bytes(), output.with_suffix(".provenance.json"): json_bytes(provenance)}
        if staged.with_suffix(".txt").is_file():
            documents[output.with_suffix(".txt")] = staged.with_suffix(".txt").read_bytes()
        publish_files(documents)
    return result


def make_record(question_meta: Mapping[str, Any], predicted_answer: dict | None, trajectory: list[dict],
                error: str | None, elapsed: float) -> dict:
    """Build the official _write_result field set; no trajectory conversion here."""
    qid = question_meta.get("question_id", question_meta.get("task_id"))
    canonical_task_ids([qid])
    sid = question_meta.get("sample_id")
    try:
        qid = native_task_id(qid, sid, question_meta.get("task_category_code"))
    except ValueError:
        raise ValueError("question/sample ID mismatch") from None
    for name in ("task_category", "task_category_code", "question"):
        if not isinstance(question_meta.get(name), str) or not question_meta[name]:
            raise ValueError("question metadata is incomplete")
    if predicted_answer is not None and not isinstance(predicted_answer, dict):
        raise ValueError("predicted answer must be a mapping or null")
    if not isinstance(trajectory, list) or any(not isinstance(s, dict) for s in trajectory):
        raise ValueError("trajectory must contain mappings")
    if error is not None and not isinstance(error, str):
        raise ValueError("error must be a string or null")
    if isinstance(elapsed, bool) or not isinstance(elapsed, (float, int)) or not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError("elapsed time must be finite and nonnegative")
    record = {"question_id": qid, "task_scoped_question_id": f"{question_meta['task_category']}::{qid}",
              "task_category": question_meta["task_category"], "task_category_code": question_meta["task_category_code"],
              "sample_id": sid, "worker_id": 0, "question": question_meta["question"],
              "predicted_answer": copy.deepcopy(predicted_answer), "error": error,
              "trajectory": copy.deepcopy(trajectory), "elapsed_time": float(elapsed), "timestamp": utc_now_iso()}
    canonical_json(record)  # Reject non-JSON/non-finite values before a JSONL writer sees them.
    return record


def official_run(project_root: str | Path, run_id: str, variant: str, *, paths_config="configs/paths.yaml", preregistration=None) -> dict[str, TaskScore]:
    """Refresh conversion, validate whole-sample gold, then use default evaluator."""
    from ddagent.eval.gold_filter import filter_gold
    from ddagent.eval.to_dora import convert_run
    from ddagent.ids import validate_run_id
    from ddagent.ledger.store import child
    from ddagent.prereg.snapshot import project_paths

    validate_run_id(run_id)
    if variant not in {"raw", "resolved"}:
        raise ValueError("invalid official variant")
    root = Path(project_root).resolve()
    paths = project_paths(root, paths_config)
    directory = child(paths.eval_root, run_id)
    conversion = read_json(directory / "conversion.json")
    preregistration = preregistration or (conversion.get("preregistration") or {}).get("path")
    convert_run(root, run_id, conversion["split"], paths_config=paths_config, source=conversion["source"],
                rref_dir=conversion.get("rref_dir"), preregistration=preregistration)
    from ddagent.hashing import sha256_file_uncached

    conversion_sha = sha256_file_uncached(directory / "conversion.json")
    filtered = filter_gold(paths.data_full / "tasks", conversion["task_ids"], paths.gold_root)
    output = directory / f"official_{variant}.json"
    run_official(directory / f"dora_{variant}", filtered, output)
    if sha256_file_uncached(directory / "conversion.json") != conversion_sha:
        raise ValueError("conversion changed during official evaluation")
    provenance_file = output.with_suffix(".provenance.json")
    provenance = read_json(provenance_file)
    provenance.update(conversion_sha256=conversion_sha, official_sha256=sha256_file_uncached(output))
    publish_files({provenance_file: json_bytes(provenance)})
    return parse_official(output, conversion["task_ids"])
