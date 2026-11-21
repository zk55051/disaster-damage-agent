"""Evaluation-only whole-sample filtering; task positions never change (04 §4)."""

import json
from collections.abc import Iterable
from pathlib import Path

from ddagent.data.dora_compat import TASKS
from ddagent.data.io import contained_path, json_bytes, publish_files, safe_relative
from ddagent.hashing import canonical_json, sha256_bytes, sha256_text


def canonical_task_ids(task_ids: Iterable[str]) -> list[str]:
    if isinstance(task_ids, (str, bytes)):
        raise ValueError("task IDs must be a nonempty unique list")
    ids = list(task_ids)
    if not ids or any(not isinstance(qid, str) for qid in ids) or len(ids) != len(set(ids)):
        raise ValueError("task IDs must be a nonempty unique list")
    for qid in ids:
        parts = qid.rsplit("_task", 1)
        if (len(parts) != 2 or not parts[0] or not parts[1].isascii() or not parts[1].isdigit()
                or str(int(parts[1])) != parts[1] or len(safe_relative(qid).parts) != 1):
            raise ValueError("invalid task ID")
    return sorted(ids)


def filter_gold(data_full_tasks_dir: str | Path, task_ids: Iterable[str], out_root: str | Path) -> Path:
    ids = canonical_task_ids(task_ids)
    wanted = set(ids)
    digest = sha256_text(canonical_json(ids))
    source_root = Path(data_full_tasks_dir).resolve(strict=True)
    destination = Path(out_root).resolve() / digest[:12]
    if destination.is_relative_to(source_root) or source_root.is_relative_to(destination):
        raise ValueError("gold filter source and output must not overlap")
    documents = {}
    sources, sample_counts, question_counts, selected_counts = {}, {}, {}, {}
    seen = set()
    for dim, stem in TASKS.items():
        name = stem + ".json"
        if not (source_root / name).exists():
            continue
        source = contained_path(source_root, name)
        content = source.read_bytes()
        sources[name] = sha256_bytes(content)
        samples = json.loads(content)
        if not isinstance(samples, list):
            raise ValueError("gold dimension must contain a list")
        kept = []
        selected = 0
        for sample in samples:
            if (not isinstance(sample, dict) or not isinstance(sample.get("sample_id"), str)
                    or not sample["sample_id"] or not isinstance(sample.get("tasks"), list)
                    or any(not isinstance(t, dict) for t in sample["tasks"])):
                raise ValueError("invalid gold sample")
            sample_ids = [f"{sample['sample_id']}_task{i}" for i in range(len(sample["tasks"]))]
            if seen.intersection(sample_ids):
                raise ValueError("duplicate gold question ID")
            seen.update(sample_ids)
            count = len(wanted.intersection(sample_ids))
            if count:
                kept.append(sample)
                selected += count
        if kept:
            documents[destination / name] = json_bytes(kept)
            sample_counts[dim] = len(kept)
            question_counts[dim] = sum(len(s["tasks"]) for s in kept)
            selected_counts[dim] = selected
    if wanted - seen:
        raise ValueError("task list contains unknown gold question IDs")
    manifest = {"schema_version": "1.0", "task_ids": ids, "task_ids_sha256": digest,
                "sample_count": sum(sample_counts.values()), "sample_counts": sample_counts,
                "question_counts": question_counts, "selected_question_counts": selected_counts,
                "source_tasks_sha256": sources,
                "filtered_tasks_sha256": {p.name: sha256_bytes(b) for p, b in documents.items()}}
    documents[destination / "filter_manifest.json"] = json_bytes(manifest)
    # A list hash alone cannot detect changed sources or corrupted caches.
    # An existing cache is immutable: validate everything before reusing it.
    if destination.exists():
        entries = list(destination.iterdir())
        if destination.is_symlink() or {p.name for p in entries} != {p.name for p in documents}:
            raise ValueError("existing filtered gold cache differs from requested snapshot")
        if any(p.is_symlink() or not p.is_file() or p.read_bytes() != documents[p] for p in entries):
            raise ValueError("existing filtered gold cache differs from requested snapshot")
        return destination
    publish_files(documents)
    return destination
