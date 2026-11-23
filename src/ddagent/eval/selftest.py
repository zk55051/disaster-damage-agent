"""Explicitly selected three-development-question official evaluator selftest."""

from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from ddagent.data.dora_compat import TASKS
from ddagent.data.io import json_bytes, publish_files, read_json
from ddagent.data.task_identity import project_task_id
from ddagent.eval.gold_filter import canonical_task_ids, filter_gold
from ddagent.eval.official import (
    TRAJECTORY_METRICS,
    _parse_results,
    make_record,
    parse_official,
    run_official,
)
from ddagent.hashing import canonical_json, sha256_bytes
from ddagent.prereg.snapshot import project_paths
from ddagent.schemas.public_task import PublicTask


def _assert_perfect(scores: dict) -> None:
    for score in scores.values():
        if (score.task_score != 1.0 or any(v != 1.0 for v in score.field_scores.values())
                or any(getattr(score, key) != 1.0 for key in TRAJECTORY_METRICS)):
            raise ValueError("official selftest requires every per-question metric to be 1.0")


def selftest(project_root: str | Path, task_ids: list[str], *, paths_config: str | Path = "configs/paths.yaml") -> Path:
    ids = canonical_task_ids(task_ids)
    if len(ids) != 3:
        raise ValueError("selftest requires exactly three distinct development questions")
    root = Path(project_root).resolve()
    paths = project_paths(root, paths_config)
    split = read_json(paths.event_split)
    if (not set(ids) <= set(split["dev_task_ids"])
            or set(ids).intersection(split["test_task_ids_all"])
            or set(split["dev_events"]).intersection(split["test_events"])):
        raise ValueError("selftest accepts development questions only")
    # Check public dev provenance before opening any gold. Never scan test manifests.
    public = {}
    for qid in ids:
        task = PublicTask.model_validate(read_json(paths.public_tasks / "dev" / (qid + ".json")))
        if task.task_id != qid or task.split != "dev" or task.event_id not in split["dev_events"]:
            raise ValueError("selftest requires matching published development manifests")
        public[qid] = task
    filtered = filter_gold(paths.data_full / "tasks", ids, paths.gold_root)
    manifest = read_json(filtered / "filter_manifest.json")
    if any(task.source_sha256 not in manifest["source_tasks_sha256"].values() for task in public.values()):
        raise ValueError("development manifest source changed before selftest")
    run_root = paths.eval_root / ("selftest_" + uuid4().hex)
    sanity_json = run_root / "sanity.json"
    sanity = run_official(None, filtered, sanity_json, sanity=True)
    _assert_perfect(_parse_results(sanity))
    documents = {}
    seen = set()
    for stem in TASKS.values():
        source = filtered / (stem + ".json")
        if not source.exists():
            continue
        lines = []
        for sample in read_json(source):
            for index, task in enumerate(sample["tasks"]):
                native = f"{sample['sample_id']}_task{index}"
                scoped = project_task_id(stem, sample['sample_id'], index)
                qid = scoped if scoped in public else native
                if qid not in public:
                    continue
                if public[qid].source_sha256 != manifest["source_tasks_sha256"][stem + ".json"]:
                    raise ValueError("development manifest source changed before selftest")
                meta = {**task, "sample_id": sample["sample_id"], "question_id": qid}
                record = make_record(meta, task["final_answer"], task["trajectory"], None, 0.0)
                lines.append(canonical_json(record))
                seen.add(qid)
        if lines:
            documents[run_root / "run" / stem / "benchmark.jsonl"] = ("\n".join(lines) + "\n").encode("utf-8")
    if seen != set(ids):
        raise ValueError("selftest gold question mapping is incomplete")
    publish_files(documents)
    evaluated_json = run_root / "official.json"
    run_official(run_root / "run", filtered, evaluated_json)
    scores = parse_official(evaluated_json, ids)
    _assert_perfect(scores)
    result = {"task_ids": ids, "sanity": {qid: asdict(s) for qid, s in parse_official(sanity_json, ids).items()},
              "prediction": {qid: asdict(s) for qid, s in scores.items()},
              "filter_manifest_sha256": sha256_bytes((filtered / "filter_manifest.json").read_bytes())}
    report = run_root / "selftest.json"
    publish_files({report: json_bytes(result)})
    return report
