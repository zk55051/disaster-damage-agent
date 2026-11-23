"""Evaluation-only whole-sample filtering; task positions never change (04 §4)."""

import json
from collections.abc import Iterable
from pathlib import Path

from ddagent.data.dora_compat import TASKS
from ddagent.data.io import contained_path, json_bytes, publish_files, safe_relative
from ddagent.data.task_identity import project_task_id, select_task_records
from ddagent.hashing import canonical_json, sha256_bytes, sha256_text


def _polygon_resource(root: Path, reference: object) -> tuple[Path, bytes]:
    """Resolve only inside tasks, using upstream's trailing-path candidates.

    DORA evaluation.py L377–391 (0463254, Apache-2.0) tries trailing
    components in order. Here absolute/traversal references and ambiguous
    candidates fail rather than reading arbitrary cwd/machine files.
    """
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("polygon resource requires a relative file reference")
    parts = safe_relative(reference).parts
    candidates = []
    for index in range(len(parts)):
        relative = Path(*parts[index:])
        candidate = root / relative
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError("polygon resource escapes tasks root")
        if candidate.is_file():
            candidates.append(relative)
    if len(candidates) != 1:
        raise ValueError("polygon resource is missing or ambiguous inside tasks root")
    relative = candidates[0]
    if relative.parts[0] in {"filter_manifest.json", *(stem + ".json" for stem in TASKS.values())}:
        raise ValueError("polygon resource conflicts with filtered task metadata")
    return relative, (root / relative).read_bytes()


def _validate_cache(destination: Path, documents: dict[Path, bytes]) -> None:
    message = "existing filtered gold cache differs from requested snapshot"
    if destination.is_symlink() or destination.resolve() != destination or not destination.is_dir():
        raise ValueError(message)
    expected_dirs = {parent for path in documents for parent in path.parents
                     if parent != destination and parent.is_relative_to(destination)}
    # Path.rglob follows Windows junctions in Python 3.11; is_symlink() alone
    # misses them. Check each entry before descending, even for internal links.
    entries = set()
    pending = [destination]
    while pending:
        for path in pending.pop().iterdir():
            if path.is_symlink() or path.resolve() != path:
                raise ValueError(message)
            entries.add(path)
            if path.is_dir():
                pending.append(path)
    if entries != set(documents) | expected_dirs:
        raise ValueError(message)
    if any(not path.is_file() or path.read_bytes() != content for path, content in documents.items()):
        raise ValueError(message)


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
    digest = sha256_text(canonical_json(ids))
    source_root = Path(data_full_tasks_dir).resolve(strict=True)
    destination = Path(out_root).resolve() / digest[:12]
    if destination.is_relative_to(source_root) or source_root.is_relative_to(destination):
        raise ValueError("gold filter source and output must not overlap")
    documents = {}
    resources = {}
    sources, sample_counts, question_counts, selected_counts = {}, {}, {}, {}
    loaded, available = {}, {}
    for dim, stem in TASKS.items():
        name = stem + ".json"
        if not (source_root / name).exists():
            continue
        content = contained_path(source_root, name).read_bytes()
        samples = json.loads(content)
        if not isinstance(samples, list):
            raise ValueError("gold dimension must contain a list")
        for sample in samples:
            if (not isinstance(sample, dict) or not isinstance(sample.get("sample_id"), str)
                    or not sample["sample_id"] or not isinstance(sample.get("tasks"), list)
                    or any(not isinstance(t, dict) for t in sample["tasks"])):
                raise ValueError("invalid gold sample")
            for index in range(len(sample["tasks"])):
                key = project_task_id(dim, sample["sample_id"], index)
                if key in available:
                    raise ValueError("duplicate gold question ID within a source")
                available[key] = key
        loaded[name] = content, samples
    wanted = set(select_task_records(available, ids).values())
    seen = set()
    for dim, stem in TASKS.items():
        name = stem + ".json"
        if name not in loaded:
            continue
        content, samples = loaded[name]
        sources[name] = sha256_bytes(content)
        kept = []
        selected = 0
        for sample in samples:
            if (not isinstance(sample, dict) or not isinstance(sample.get("sample_id"), str)
                    or not sample["sample_id"] or not isinstance(sample.get("tasks"), list)
                    or any(not isinstance(t, dict) for t in sample["tasks"])):
                raise ValueError("invalid gold sample")
            sample_ids = [project_task_id(dim, sample['sample_id'], i) for i in range(len(sample["tasks"]))]
            if seen.intersection(sample_ids):
                raise ValueError("duplicate gold question ID")
            seen.update(sample_ids)
            count = len(wanted.intersection(sample_ids))
            if count:
                kept.append(sample)
                selected += count
                # Whole-sample filtering also retains unselected tasks. Their
                # polygon resources are required by the official sanity run.
                for task in sample["tasks"]:
                    spec = task.get("eval_spec", {})
                    if not isinstance(spec, dict):
                        raise ValueError("invalid gold eval_spec")
                    for field, kind in spec.items():
                        if kind != "polygon_iou":
                            continue
                        answer = task.get("final_answer")
                        if not isinstance(answer, dict):
                            raise ValueError("polygon resource requires a gold answer mapping")
                        relative, data = _polygon_resource(source_root, answer.get(field))
                        resources[relative.as_posix()] = data
        if kept:
            documents[destination / name] = json_bytes(kept)
            sample_counts[dim] = len(kept)
            question_counts[dim] = sum(len(s["tasks"]) for s in kept)
            selected_counts[dim] = selected
    if wanted - seen:
        raise ValueError("task list contains unknown gold question IDs")
    manifest = {"schema_version": "1.1", "task_ids": ids, "task_ids_sha256": digest,
                "sample_count": sum(sample_counts.values()), "sample_counts": sample_counts,
                "question_counts": question_counts, "selected_question_counts": selected_counts,
                "source_tasks_sha256": sources,
                "filtered_tasks_sha256": {p.name: sha256_bytes(b) for p, b in documents.items()},
                "polygon_resources": [{"source_path": name, "output_path": name,
                                       "source_sha256": sha256_bytes(data), "output_sha256": sha256_bytes(data)}
                                      for name, data in sorted(resources.items())]}
    documents.update({destination / name: data for name, data in resources.items()})
    documents[destination / "filter_manifest.json"] = json_bytes(manifest)
    # A list hash alone cannot detect changed sources or corrupted caches.
    # An existing cache is immutable: validate everything before reusing it.
    if destination.exists() or destination.is_symlink() or destination.resolve() != destination:
        _validate_cache(destination, documents)
        return destination
    publish_files(documents)
    return destination
