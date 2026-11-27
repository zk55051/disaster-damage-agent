"""Official conversion over the entire selected split (04 §3)."""

import re
from dataclasses import dataclass
from pathlib import Path

from ddagent.data.dora_compat import TASKS
from ddagent.data.io import json_bytes, publish_files, read_json
from ddagent.data.task_identity import native_task_id
from ddagent.eval.gold_filter import canonical_task_ids
from ddagent.eval.official import make_record
from ddagent.eval.steps import GatewayRun, Step, dora_records, gateway_steps, is_dora, read_gateway
from ddagent.hashing import canonical_json, sha256_bytes, sha256_file_uncached, sha256_text
from ddagent.ids import validate_run_id
from ddagent.ledger.store import child
from ddagent.prereg.snapshot import project_paths
from ddagent.schemas.public_task import PublicTask


def map_handles(value, mapping: dict):
    if isinstance(value, dict):
        return {k: map_handles(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [map_handles(v, mapping) for v in value]
    return mapping.get(value, value) if isinstance(value, str) else value


def chosen_submit(run: GatewayRun):
    accepted = [s for s in run.submits if s.verdict in {"accepted", "accepted_unverified"}]
    return accepted[-1] if accepted else next((s for s in reversed(run.submits) if s.submitted_by == "fallback"), None)


def trajectory(steps: list[Step], mapping: dict, variant: str) -> list[dict]:
    if variant not in {"raw", "resolved"}:
        raise ValueError("invalid conversion variant")
    result = []
    for step in steps:
        if not is_dora(step) or step.status == "REPLAYED":
            continue
        args = step.args_resolved if variant == "resolved" and step.args_resolved is not None else step.args_raw
        args = map_handles({k: v for k, v in args.items() if k != "session"}, mapping)
        obs = step.raw_output if step.status == "SUCCEEDED" else step.error
        result.append({"call": f"{step.tool.replace('.', '_')}({', '.join(args)})", "args": args,
                       "obs": [{"text": canonical_json(obs)}]})
    return result


def convert_session(public: PublicTask, run: GatewayRun | None, variant: str) -> dict:
    meta = {**public.model_dump(mode="json"), "question_id": public.task_id}
    if run is None:
        record = make_record(meta, None, [], "missing_run", 0)
        record["timestamp"] = None  # No observed execution timestamp.
        return record
    mapping = {h: ref.rel_path for h, ref in public.input_handles.items()}
    mapping.update({h: a.path for h, a in run.registry.artifacts.items()})
    selected = chosen_submit(run)
    state = run.session.state
    reason = run.session.state_history[-1].reason if run.session.state_history else ""
    error = f"{state}: {reason}" if state in {"expired", "infra_aborted", "aborted"} else None
    record = make_record(meta, map_handles(selected.answer, mapping) if selected else None,
        trajectory(gateway_steps(run), mapping, variant), error, run.replay.get("timing", {}).get("wall_s", 0))
    record["timestamp"] = run.session.created_at
    return record


@dataclass
class RunContext:
    paths: object
    run_id: str
    split: str
    public: dict[str, PublicTask]
    sessions: dict[str, GatewayRun | None]
    source: str
    preregistration: dict | None = None


def load_run(project_root: Path, run_id: str, split: str, *, paths_config="configs/paths.yaml",
             source: str = "auto", preregistration=None) -> RunContext:
    validate_run_id(run_id)
    if split not in {"dev", "test"} or source not in {"auto", "gateway", "rgold", "rref"}:
        raise ValueError("invalid evaluation selection")
    paths = project_paths(project_root, paths_config)
    binding = None
    if split == "test":
        from ddagent.prereg.verify import verify

        if not verify(project_root, paths_config=paths_config, require_stage2=False, preregistration=preregistration)["ok"]:
            raise ValueError("test evaluation requires valid frozen selection")
        from ddagent.prereg.selection import identity, select

        binding = identity(project_root.resolve(), select(project_root, paths.preregistration, preregistration))
    partition = read_json(paths.event_split)
    ids = canonical_task_ids(partition[f"{split}_task_ids"])
    if set(partition["dev_events"]) & set(partition["test_events"]):
        raise ValueError("split events overlap")
    public = {}
    for qid in ids:
        task = PublicTask.model_validate(read_json(child(paths.public_tasks, split, qid + ".json")))
        if task.task_id != qid or task.split != split or task.event_id not in partition[f"{split}_events"]:
            raise ValueError("public manifest differs from split")
        public[qid] = task
    locations = {"gateway": child(paths.runs_root, run_id), "rgold": child(paths.eval_root, "rgold_runs", run_id)}
    existing = [name for name, path in locations.items() if path.exists()]
    if source == "auto":
        if len(existing) > 1:
            raise ValueError("run ID exists in both gateway and R-gold trees; select source explicitly")
        source = existing[0] if existing else "gateway"
    directory = locations.get(source)
    sessions = dict.fromkeys(ids)
    if directory is not None and directory.exists():
        for task_dir in directory.iterdir():
            if not task_dir.is_dir():
                continue
            if task_dir.name not in public:
                raise ValueError("unknown task ID in run")
            attempts = []
            for attempt in task_dir.iterdir():
                if not attempt.is_dir() or not re.fullmatch(r"a[1-9][0-9]*", attempt.name):
                    raise ValueError("invalid attempt directory")
                run = read_gateway(child(directory, task_dir.name, attempt.name))
                selected = child(attempt, "preregistration_binding.json")
                if selected.exists() and read_json(selected) != binding:
                    raise ValueError("session registration differs from evaluation")
                if preregistration is not None and split == "test" and not selected.exists():
                    raise ValueError("explicit version requires session binding")
                if (run.session.run_id, run.session.task_id, run.session.attempt_id) != (run_id, task_dir.name, attempt.name):
                    raise ValueError("session identity differs from directory")
                if run.session.public_task_sha256 != sha256_file_uncached(child(paths.public_tasks, split, task_dir.name + ".json")):
                    raise ValueError("session public manifest hash differs")
                attempts.append((int(attempt.name[1:]), run))
            if attempts:
                sessions[task_dir.name] = max(attempts, key=lambda item: item[0])[1]
    return RunContext(paths, run_id, split, public, sessions, source, binding)


def input_fingerprint(context: RunContext, rref_dir=None) -> dict:
    """Hash precisely the durable inputs consumed by conversion/strict metrics."""
    files = {}
    for qid, run in context.sessions.items():
        if run is None:
            continue
        root = context.paths.eval_root / "rgold_runs" if context.source == "rgold" else context.paths.runs_root
        directory = child(root, context.run_id, qid, run.session.attempt_id)
        for name in ("session.json", "inputs.json", "ledger.json", "artifacts.json", "calls.jsonl", "submits.jsonl",
                     "replay_record.json", "preregistration_binding.json"):
            path = child(directory, name)
            files[f"{qid}/{run.session.attempt_id}/{name}"] = sha256_file_uncached(path) if path.exists() else None
        if run.fallback_provenance is not None:
            for name in ("fallback.json", "evidence/bundle.json", "runner/fallback_selection.json"):
                path = child(directory, *name.split("/"))
                files[f"{qid}/{run.session.attempt_id}/{name}"] = sha256_file_uncached(path) if path.exists() else None
    if rref_dir is not None:
        directory = Path(rref_dir).resolve()
        files.update({"rref/" + path.relative_to(directory).as_posix(): sha256_file_uncached(path)
                      for path in sorted(directory.rglob("benchmark.jsonl"))})
        selected = directory / "preregistration_binding.json"
        if selected.exists() and read_json(selected) != context.preregistration:
            raise ValueError("R-ref registration binding differs")
        files["rref/preregistration_binding.json"] = sha256_file_uncached(selected) if selected.exists() else None
    value = {"source_files": files, "public": {q: sha256_file_uncached(child(context.paths.public_tasks,
        context.split, q + ".json")) for q in context.public}, "preregistration": context.preregistration,
        "event_split_sha256": sha256_file_uncached(context.paths.event_split)}
    return {"inputs": value, "sha256": sha256_text(canonical_json(value))}


def validate_conversion(context: RunContext, conversion: dict, directory: Path) -> None:
    if conversion.get("input_fingerprint") != input_fingerprint(context, conversion.get("rref_dir")):
        raise ValueError("conversion source bytes changed; convert and evaluate again")
    hashes = {p.relative_to(directory).as_posix(): sha256_file_uncached(p)
              for variant in ("raw", "resolved") for p in sorted((directory / f"dora_{variant}").rglob("benchmark.jsonl"))}
    if hashes != conversion.get("benchmark_sha256"):
        raise ValueError("converted benchmark bytes changed; evaluate again")


def convert_run(project_root: str | Path, run_id: str, split: str, *, paths_config="configs/paths.yaml",
                source="auto", rref_dir: str | Path | None = None, preregistration=None) -> Path:
    if (source == "rref") != (rref_dir is not None):
        raise ValueError("R-ref conversion requires source=rref and an explicit run directory")
    context = load_run(Path(project_root), run_id, split, paths_config=paths_config, source=source, preregistration=preregistration)
    fingerprint = input_fingerprint(context, rref_dir)
    destination = child(context.paths.eval_root, run_id)
    if (destination / "conversion.json").exists():
        previous = read_json(destination / "conversion.json")
        if (previous["split"], previous["source"], set(previous["task_ids"])) != (split, context.source, set(context.public)):
            raise ValueError("run evaluation selection changed; use a new run ID")
        if previous.get("preregistration") != context.preregistration:
            raise ValueError("run evaluation registration changed; use a new run ID")
    references = dora_records(rref_dir, context.public) if rref_dir is not None else {}
    if set(references) - context.public.keys():
        raise ValueError("unknown R-ref question ID")
    documents = {}
    for variant in ("raw", "resolved"):
        groups = {}
        for qid, public in context.public.items():
            stem = TASKS.get(public.task_category_code.lower())
            if stem is None:
                raise ValueError("unknown task category code")
            if context.source == "rref" and qid in references:
                row = references[qid]
                if row.get("sample_id") != public.sample_id:
                    raise ValueError("R-ref sample identity mismatch")
                answer = row.get("predicted_answer")
                if answer is not None and not isinstance(answer, dict) and not row.get("error"):
                    raise ValueError("invalid R-ref answer")
                record = make_record({**public.model_dump(mode="json"), "question_id": qid},
                    answer if isinstance(answer, dict) else None, row.get("trajectory", []), row.get("error"), row.get("elapsed_time", 0))
                record["timestamp"] = row.get("timestamp")
            else:
                record = convert_session(public, context.sessions[qid], variant)
            groups.setdefault(stem, []).append(record)
        for stem, records in groups.items():
            wanted = {native_task_id(qid, p.sample_id, p.task_category_code)
                      for qid, p in context.public.items() if TASKS[p.task_category_code.lower()] == stem}
            actual = [r["question_id"] for r in records]
            if len(actual) != len(set(actual)) or set(actual) != wanted:
                raise ValueError("converted question set differs from split or has duplicates")
            documents[destination / f"dora_{variant}" / stem / "benchmark.jsonl"] = (
                "\n".join(canonical_json(r) for r in records) + "\n").encode("utf-8")
    if fingerprint != input_fingerprint(context, rref_dir):
        raise ValueError("conversion inputs changed during read")
    metadata = {"run_id": run_id, "split": split,
        "source": context.source, "task_ids": list(context.public), "preregistration": context.preregistration,
        "input_fingerprint": fingerprint,
        "benchmark_sha256": {p.relative_to(destination).as_posix(): sha256_bytes(content) for p, content in documents.items()},
        "rref_dir": str(Path(rref_dir).resolve()) if rref_dir is not None else None,
        "attempts": {qid: r.session.attempt_id if r else None for qid, r in context.sessions.items()}}
    provenance = {qid: run.fallback_provenance for qid, run in context.sessions.items()
                  if run is not None and run.fallback_provenance is not None}
    if provenance:
        metadata["fallback_provenance"] = provenance
    documents[destination / "conversion.json"] = json_bytes(metadata)
    publish_files(documents)
    return destination
