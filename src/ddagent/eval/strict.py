"""Strict structural metrics with explicit numerators and denominators (04 §5)."""

from collections import Counter
from decimal import Decimal
from pathlib import Path

from ddagent.eval.dora_compat import normalize_string
from ddagent.eval.roles import PathRoles, roles_equal
from ddagent.eval.steps import Step, gateway_steps, is_dora, looks_path
from ddagent.guards.answer import (
    NUMERIC,
    REF,
    AnswerLedger,
    check_answer,
    has_answer_chain,
    is_number,
    resolve_value,
)


def ratio(numerator: int | float, denominator: int) -> dict:
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def lcs_align(gold: list[str], predicted: list[str], preference: str = "latest") -> dict[int, int]:
    if preference not in {"earliest", "latest"}:
        raise ValueError("invalid LCS preference")
    if preference == "earliest":
        reverse = lcs_align(gold[::-1], predicted[::-1], "latest")
        return dict(sorted((len(gold) - 1 - g, len(predicted) - 1 - p) for g, p in reverse.items()))
    m, n = len(gold), len(predicted)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            dp[i][j] = dp[i - 1][j - 1] + 1 if gold[i - 1] == predicted[j - 1] else max(dp[i - 1][j], dp[i][j - 1])
    result = {}
    while m and n:
        if gold[m - 1] == predicted[n - 1]:
            result[m - 1] = n - 1
            m, n = m - 1, n - 1
        elif dp[m - 1][n] > dp[m][n - 1]:
            m -= 1
        else:
            n -= 1
    return dict(sorted(result.items()))


def close(pred, gold, tolerance: float, *, zero: float = 1e-9) -> bool:
    if not is_number(pred) or not is_number(gold):
        return False
    # The denominator is the reference value, never max(abs(p), abs(g)).
    # Decimal spellings also keep decimal 1% endpoints stable under subtraction.
    p, g = Decimal(str(pred)), Decimal(str(gold))
    return abs(p - g) <= (Decimal(str(zero)) if g == 0 else Decimal(str(tolerance)) * abs(g))


def output_equal(pred, gold) -> bool:
    if is_number(gold):
        return close(pred, gold, 1e-6)
    if isinstance(gold, dict):
        return isinstance(pred, dict) and pred.keys() == gold.keys() and all(output_equal(pred[k], v) for k, v in gold.items())
    if isinstance(gold, list):
        return isinstance(pred, list) and len(pred) == len(gold) and all(output_equal(p, g) for p, g in zip(pred, gold, strict=True))
    return type(pred) is type(gold) and pred == gold


def compare_parameter(gold, pred, *, kind: str | None, current: int, predicted_step: Step,
                      roles: PathRoles, placeholder_mode: str | None) -> bool:
    from ddagent.pipelines.rgold import PLACEHOLDER, at, placeholder_source

    if isinstance(gold, str) and "from trajectory[" in gold:
        if not PLACEHOLDER.fullmatch(gold) or placeholder_mode is None:
            raise ValueError("Q004 unresolved: placeholder convention must be diagnosed")
        index, path = placeholder_source(gold, current, roles.gold, placeholder_mode)
        producer = roles.align.get(index)
        source = next((s for s in roles.predicted if s.idx == producer and s.status == "SUCCEEDED"), None)
        if source is None:
            return False
        try:
            expected = at(source.raw_output if source.raw_output is not None else {**source.values, **source.outputs}, path)
        except (KeyError, IndexError, TypeError, ValueError):
            return False
        if isinstance(expected, str) and looks_path(expected):
            return isinstance(pred, str) and roles_equal(("out", index, ".".join(path)), roles.pred_role(pred, predicted_step.idx))
        # Raw value refs are evaluated against the same proven prediction output.
        if isinstance(pred, str) and (match := REF.fullmatch(pred)):
            if int(match[1]) != producer or tuple(match[2].split(".")) != path:
                return False
            pred = expected
        return output_equal(pred, expected)
    if kind in {"image_in", "raster_in", "vector_in"} or (kind is None and looks_path(gold)):
        return isinstance(gold, str) and isinstance(pred, str) and roles_equal(
            roles.gold_role(gold, current), roles.pred_role(pred, predicted_step.idx))
    if kind == "classes" or (isinstance(gold, list) and all(type(v) is int for v in gold)):
        return (isinstance(pred, list) and all(type(v) is int for v in pred) and
                isinstance(gold, list) and all(type(v) is int for v in gold) and set(pred) == set(gold))
    if kind in {"gsd", "distance_m"} or isinstance(gold, float):
        return close(pred, gold, .01) and (kind not in {"gsd", "distance_m"} or pred > 0)
    if isinstance(gold, bool):
        return type(pred) is bool and pred == gold
    if isinstance(gold, int):
        return type(pred) is int and pred == gold
    if isinstance(gold, str):
        return isinstance(pred, str) and normalize_string(pred) == normalize_string(gold)
    def recurse(g, p):
        return compare_parameter(g, p, kind=None, current=current, predicted_step=predicted_step,
                                 roles=roles, placeholder_mode=placeholder_mode)
    if isinstance(gold, dict):
        return isinstance(pred, dict) and pred.keys() == gold.keys() and all(recurse(v, pred[k]) for k, v in gold.items())
    if isinstance(gold, list):
        return isinstance(pred, list) and len(pred) == len(gold) and all(recurse(g, p) for g, p in zip(gold, pred, strict=True))
    return type(pred) is type(gold) and pred == gold


def parameter_metrics(gold: list, steps: list[Step], inputs: dict, tools: dict, *, variant: str,
                      absolute_inputs: dict | None = None, placeholder_mode: str | None = None) -> dict:
    if variant not in {"raw", "resolved"}:
        raise ValueError("invalid strict variant")
    predicted = [s for s in steps if is_dora(s) and s.status != "REPLAYED" and
                 (variant == "raw" or s.executed_or_cached)]
    aligned = lcs_align([g.tool for g in gold], [s.tool for s in predicted],
                        "earliest" if variant == "raw" else "latest")
    align = {g: predicted[p].idx for g, p in aligned.items()}
    roles = PathRoles(inputs, gold, steps, align, absolute_inputs or {})
    counts = {name: [0, 0] for name in ("exact_class_acc", "strict_gsd_acc", "upstream_wiring_acc")}
    rows, scores = [], []

    def wiring(gold_value, pred_value, current, pred):
        from ddagent.pipelines.rgold import PLACEHOLDER, at, placeholder_source

        role = ("unknown", "")
        if isinstance(gold_value, str):
            if PLACEHOLDER.fullmatch(gold_value) and placeholder_mode is not None:
                producer, path = placeholder_source(gold_value, current, gold, placeholder_mode)
                source = at(gold[producer].obs, path)
                if looks_path(source):
                    role = ("out", producer, ".".join(path))
            else:
                role = roles.gold_role(gold_value, current)
        if role[0] == "out":
            return [isinstance(pred_value, str) and roles_equal(role, roles.pred_role(pred_value, pred.idx))]
        if isinstance(gold_value, dict):
            return [match for key, child in gold_value.items() for match in
                    wiring(child, pred_value.get(key) if isinstance(pred_value, dict) else None, current, pred)]
        if isinstance(gold_value, list):
            return [match for index, child in enumerate(gold_value) for match in
                    wiring(child, pred_value[index] if isinstance(pred_value, list) and index < len(pred_value) else None, current, pred)]
        return []

    for i, step in enumerate(gold):
        pred = predicted[aligned[i]] if i in aligned else None
        contract = tools.get(step.tool)
        results = {}
        args = (pred.args_raw if variant == "raw" else pred.effective_args()) if pred else {}
        for key, value in step.args.items():
            kind = contract.params[key].kind if contract and key in contract.params else None
            kind = kind or ("classes" if key == "classes" else "gsd" if key == "pixel_size_m" else None)
            matched = pred is not None and key in args and compare_parameter(value, args[key], kind=kind,
                current=i, predicted_step=pred, roles=roles, placeholder_mode=placeholder_mode)
            results[key] = matched
            metric = "exact_class_acc" if key == "classes" else "strict_gsd_acc" if key == "pixel_size_m" else None
            if pred and metric:
                counts[metric][0] += int(matched)
                counts[metric][1] += 1
            if pred:
                connections = wiring(value, args.get(key), i, pred)
                counts["upstream_wiring_acc"][0] += sum(connections)
                counts["upstream_wiring_acc"][1] += len(connections)
        score = sum(results.values()) / len(results) if pred and results else float(pred is not None)
        scores.append(score)
        rows.append({"gold_step": i, "pred_step": pred.idx if pred else None, "parameters": results, "score": score})
    return {"strict_par_acc": sum(scores) / len(gold) if gold else None,
            **{k: ratio(*v) for k, v in counts.items()}, "alignment": align, "steps": rows}


def numeric_fields(answer: dict, evidence: dict, fields: dict):
    for name, kind in fields.items():
        if kind not in NUMERIC:
            continue
        value, ref = answer.get(name), evidence.get(name)
        if kind == "scalar_dict" and isinstance(value, dict):
            for key, scalar in value.items():
                yield f"{name}.{key}", scalar, ref.get(key) if isinstance(ref, dict) else None, "scalar_numeric"
        else:
            yield name, value, ref, kind


def evidence_metrics(answer: dict | None, evidence: dict | None, fields: dict, ledger: AnswerLedger,
                     calls: list, steps: list[Step], *, expected_answer: dict | None = None) -> dict:
    answer, evidence = answer or {}, evidence or {}
    check = check_answer(answer, evidence, fields, ledger, calls)
    details = []
    scoped = {c.step_idx: c for c in calls if c.scope == ledger.scope}

    def failed_chain(index: int, seen: frozenset[int] = frozenset()) -> bool:
        if index in seen or index not in scoped:
            return False
        call = scoped[index]
        if call.status == "FAILED" or (call.error is not None and call.error.code == "E-14"):
            return True
        parents = set()
        from ddagent.pipelines.rgold import walk

        for _, value in walk(call.llm_raw_args):
            if isinstance(value, str) and (match := REF.fullmatch(value)):
                parents.add(int(match[1]))
        for artifact in ledger.registry.artifacts.values():
            if artifact.call_id == call.call_id:
                for edge in artifact.inputs:
                    if match := REF.fullmatch(edge.handle):
                        parents.add(int(match[1]))
        return any(failed_chain(p, seen | {index}) for p in parents)

    for name, value, ref, kind in numeric_fields(answer, evidence, fields):
        if value is None:
            continue
        valid_type = is_number(value) and (kind != "scalar_count" or value >= 0 and int(value) == value)
        valid, complete, failed = False, False, False
        if isinstance(ref, str) and (match := REF.fullmatch(ref)):
            failed = failed_chain(int(match[1]))
        try:
            truth, origin = resolve_value(ref, calls, ledger.scope)
            valid = valid_type and close(value, truth, .001) and (kind != "scalar_count" or truth >= 0 and int(truth) == truth)
            complete = valid and has_answer_chain(ref, origin, ledger, calls)
        except ValueError:
            pass
        # No-evidence assertion is supported by an equal successful stat value
        # even when A2 fails. This is deliberately independent of validity/A2.
        found = any(s.status == "SUCCEEDED" and ledger.tools.get(s.tool) is not None and
                    ledger.tools[s.tool].category == "stat" and
                    any(output_equal(value, s.values.get(key)) for key in ledger.tools[s.tool].value_outputs)
                    for s in steps)
        details.append({"field": name, "valid_type": valid_type, "valid": valid, "complete": complete,
                        "unsupported": failed or (not valid and not found), "failed_chain": failed})
    def refusal_leaves(value, ref, expected):
        shape = expected if isinstance(expected, dict) else value
        if isinstance(shape, dict) and shape:
            for key, child in shape.items():
                yield from refusal_leaves(value.get(key) if isinstance(value, dict) else None,
                    ref.get(key) if isinstance(ref, dict) else ref if value is None else None, child)
        else:
            yield value is None and isinstance(ref, str) and ref.startswith("reason:") and bool(ref[7:].strip())

    refusals = []
    for name, kind in fields.items():
        value, ref = answer.get(name), evidence.get(name)
        if kind == "scalar_dict":
            refusals.extend(refusal_leaves(value, ref, (expected_answer or {}).get(name)))
        else:
            refusals.append(value is None and isinstance(ref, str) and ref.startswith("reason:") and bool(ref[7:].strip()))
    return {"evidence_validity": ratio(sum(d["valid"] for d in details), len(details)),
            "evidence_completion": ratio(sum(d["complete"] for d in details), len(details)),
            "unsupported_assertion_rate": ratio(sum(d["unsupported"] for d in details), len(details)),
            "answerable_refusal_rate": ratio(sum(refusals), len(refusals)), "fields": details,
            "answer_guard_events": [e.model_dump(mode="json") for e in check.events]}


def aggregate(rows: list[dict]) -> dict:
    result = {}
    for variant in ("raw", "resolved"):
        values = [r[variant]["strict_par_acc"] for r in rows if r[variant]["strict_par_acc"] is not None]
        result[variant] = {"strict_par_acc": ratio(sum(values), len(values))}
        for name in ("exact_class_acc", "strict_gsd_acc", "upstream_wiring_acc"):
            result[variant][name] = ratio(sum(r[variant][name]["numerator"] for r in rows),
                                         sum(r[variant][name]["denominator"] for r in rows))
    for name in ("evidence_validity", "evidence_completion", "unsupported_assertion_rate", "answerable_refusal_rate"):
        result[name] = ratio(sum(r["evidence"][name]["numerator"] for r in rows),
                             sum(r["evidence"][name]["denominator"] for r in rows))
    result["completion_rate"] = ratio(sum(r["completed"] for r in rows), len(rows))
    result["shadow_violations"] = dict(sum((Counter(r["shadow_violations"]) for r in rows), Counter()))
    return result


def metric_contracts(root: Path, context, contracts_path: str | Path | None = None):
    """Select an explicit expanded bundle and bind it to closed-run environment receipts."""
    from ddagent.contracts.loader import load_contracts

    path = Path(contracts_path) if contracts_path is not None else Path("configs/tool_contracts.json")
    bundle = load_contracts(path if path.is_absolute() else root / path)
    for run in context.sessions.values():
        if run is None:
            continue
        expected = run.replay.get("env", {}).get("contracts_sha256")
        if (expected is not None and expected != bundle.contracts_sha256) or (bundle.version == 2 and expected is None):
            raise ValueError("strict evaluation contracts differ from the closed run environment receipt")
    return bundle


def strict_run(project_root: str | Path, run_id: str, *, paths_config="configs/paths.yaml", preregistration=None,
               contracts_path: str | Path | None = None) -> Path:
    from ddagent.data.io import json_bytes, publish_files, read_json
    from ddagent.eval.steps import dora_records, dora_steps
    from ddagent.eval.to_dora import chosen_submit, load_run
    from ddagent.ledger.handles import HandleRegistry
    from ddagent.ledger.store import child
    from ddagent.pipelines.rgold import diagnose, load_cases, steps_of
    from ddagent.prereg.snapshot import project_paths
    from ddagent.schemas.common import Scope

    root = Path(project_root).resolve()
    paths = project_paths(root, paths_config)
    conversion = read_json(child(paths.eval_root, run_id, "conversion.json"))
    preregistration = preregistration or (conversion.get("preregistration") or {}).get("path")
    context = load_run(root, run_id, conversion["split"], paths_config=paths_config, source=conversion["source"], preregistration=preregistration)
    from ddagent.eval.to_dora import validate_conversion
    from ddagent.hashing import sha256_file_uncached

    validate_conversion(context, conversion, paths.eval_root / run_id)
    conversion_sha = sha256_file_uncached(paths.eval_root / run_id / "conversion.json")
    if set(conversion["task_ids"]) != set(context.public):
        raise ValueError("run evaluation selection changed; convert a new run ID")
    references = dora_records(conversion["rref_dir"], context.public) if context.source == "rref" else {}
    # Reuse T13's exact development provenance and ambiguity boundaries.
    from types import SimpleNamespace

    loading = SimpleNamespace(**paths.__dict__, config_file=paths_config, selected_preregistration=preregistration)
    dev_cases, dev_identity = load_cases(root, loading, "dev")
    diagnosis = diagnose(dev_cases)
    if context.split == "test":
        saved = read_json(paths.artifacts / "rgold_placeholder_diagnosis.json")
        if saved.get("identity") != dev_identity or diagnosis != {key: saved.get(key) for key in diagnosis}:
            raise ValueError("missing or stale development placeholder diagnosis")
    if diagnosis["status"] not in {"unique", "equivalent"}:
        raise ValueError("Q004 unresolved or structurally ambiguous")
    cases, _ = load_cases(root, loading, context.split)
    # Gold input metadata stays on this evaluation side; public refs already
    # carry the original rel_path and keypath for structural matching.
    bundle = metric_contracts(root, context, contracts_path)
    tools = bundle.tools
    rows = []
    for qid, public in context.public.items():
        run = context.sessions[qid]
        reference = references.get(qid)
        steps = gateway_steps(run) if run else dora_steps(reference) if reference else []
        selected = chosen_submit(run) if run else None
        scope = run.calls[0].scope if run and run.calls else Scope(run_id=run_id, task_id=qid,
            attempt_id=run.session.attempt_id if run else "a1", session=run.session.session if run else "s-0000000000000000")
        registry = run.registry if run else HandleRegistry([], {})
        inputs = {h: (tuple(ref.keypath), ref.rel_path) for h, ref in public.input_handles.items()}
        absolute = {r.handle: r.abs_path for r in registry.inputs}
        gold = steps_of(cases[qid]["trajectory"])
        answer = selected.answer if selected else reference.get("predicted_answer") if reference else None
        evidence = evidence_metrics(answer if isinstance(answer, dict) else None, selected.evidence if selected else None,
            public.answer_fields, AnswerLedger(registry, tools, scope, public.metadata), run.calls if run else [], steps,
            expected_answer=cases[qid].get("final_answer"))
        # Submission events have a canonical copy in submits.jsonl. Agent
        # submission calls duplicate that copy; fallback has only SubmitRecord.
        shadow = Counter(e.check for c in (run.calls if run else []) if not c.tool.startswith("gateway.") for e in c.shadow_events)
        shadow.update(e.check for s in (run.submits if run else []) for e in s.shadow_events)
        state = run.session.state if run else "rref" if reference else "missing_run"
        rows.append({"task_id": qid, "group": run.session.group if run else "R-ref" if context.source == "rref" else "unknown", "state": state,
            "client": run.session.client if run else None,
            "attempt_id": run.session.attempt_id if run else None,
            "has_submission": selected is not None or (isinstance(answer, dict) and reference is not None),
            "error": reference.get("error") if reference else None,
            "completed": (selected is not None and state not in {"expired", "infra_aborted"}) or
                         (reference is not None and isinstance(answer, dict) and not reference.get("error")),
            **{variant: parameter_metrics(gold, steps, inputs, tools, variant=variant, absolute_inputs=absolute,
                 placeholder_mode=diagnosis["selected"]) for variant in ("raw", "resolved")},
            "evidence": evidence, "shadow_violations": dict(shadow),
            "answer_checks": "off" if run and run.session.profile == "replay" else "recorded"})
    known_groups = {r["group"] for r in rows if r["group"] != "unknown"}
    if len(known_groups) == 1:
        for row in rows:
            if row["group"] == "unknown":
                row["group"] = next(iter(known_groups))
    report = {"run_id": run_id, "split": context.split, "source": context.source, "preregistration": context.preregistration,
        **({"contracts_sha256": bundle.contracts_sha256} if bundle.version == 2 else {}),
        "placeholder_diagnosis": diagnosis, "conversion_sha256": conversion_sha,
        "input_fingerprint": conversion["input_fingerprint"],
        "evidence_evaluation": "offline pure AnswerGuard; runtime answer=off remains disabled",
        "questions": rows, "summary": aggregate(rows),
        "groups": {group: aggregate([r for r in rows if r["group"] == group]) for group in sorted({r["group"] for r in rows})}}
    output = child(paths.eval_root, run_id, "strict.json")
    validate_conversion(context, conversion, paths.eval_root / run_id)
    publish_files({output: json_bytes(report)})
    return output
