"""Auditable twelve-section report, rendered exclusively from saved JSON (04 §9)."""

import json
import math
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from ddagent.data.io import read_json
from ddagent.eval.faults import collect_faults, summarize_faults
from ddagent.eval.official import parse_official
from ddagent.eval.parity import build_parity, record_from_gateway
from ddagent.eval.stats import group_stats, paired_stats
from ddagent.eval.strict import aggregate, ratio
from ddagent.hashing import sha256_file_uncached
from ddagent.ids import validate_run_id
from ddagent.ledger import store as disk
from ddagent.prereg.snapshot import project_paths
from ddagent.schemas.session import Session
from ddagent.timeutil import utc_now_iso

TITLES = (
    "运行概况", "主结果", "严格指标", "配对比较", "继续/止损自动判定", "误差归因",
    "关键错误与 shadow 违规", "成本与耗时", "AgentArts 平台对照", "R-ref 对照（官方 runner）",
    "故障注入集（合成，不计入基准分）", "附录",
)
PARAMETERS = ("strict_par_acc", "exact_class_acc", "strict_gsd_acc", "upstream_wiring_acc")
EVIDENCE = ("evidence_validity", "evidence_completion", "unsupported_assertion_rate", "answerable_refusal_rate")
RUN_IDENTITIES = {**{g: (g, "local_runner") for g in ("G0", "G1", "G2", "G3")},
                  "AA-G3": ("G3", "agentarts_batch"), "RGOLD": ("RGOLD", "rgold"), "RREF": ("R-ref", None)}


def _number(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _rate(value):
    return value.get("value") if isinstance(value, dict) else value


def decisions(groups: dict, comparisons: dict, strict: dict, guards: dict, *, n_tasks: int,
              costs: dict | None = None, complete: bool = True) -> list[dict]:
    """Unknown/qualitative evidence remains pending, with no invented cutoffs."""
    rows = []
    def add(rule, condition, evidence, action):
        status = "PENDING_MANUAL" if condition is None else "PASS" if condition else "FAIL"
        rows.append({"rule": rule, "status": status, "evidence": evidence, "action": action, "manual_signature": ""})
    def compare(a, b, op):
        return op(a, b) if complete and _number(a) and _number(b) else None
    def metric(group, name):
        data = strict.get(group, {})
        if data.get("coverage_complete") is not True:
            return None
        return _rate(data.get("resolved", {}).get(name) if name in PARAMETERS else data.get(name))
    core = comparisons.get("G2-G1", {})
    threshold = math.ceil(.15 * n_tasks)
    add("核心(a)：稳定解决净增", compare(core.get("net_gain"), threshold, lambda a, b: a >= b),
        {"net_gain": core.get("net_gain"), "threshold": threshold}, "满足核心机制继续主张的必要条件")
    gains = core.get("gained_tasks")
    per_task = {q: guards.get(q) for q in gains} if gains is not None else {}
    guard_ok = (all(bool(v) for v in per_task.values()) if all(v is not None for v in per_task.values()) else None)
    add("核心(b)：逐道净增题的绑定/拦截证据", guard_ok if complete and gains is not None else None,
        {"gained_tasks": gains, "guard_records": per_task}, "逐题复核 guard_events 与改善之间的关系")
    changes = {name: {"G2": metric("G2", name), "G1": metric("G1", name)}
               for name in ("strict_par_acc", "upstream_wiring_acc")}
    values = [compare(v["G2"], v["G1"], lambda a, b: a > b) for v in changes.values()]
    add("核心(c)：落地参数与接线均提高", all(values) if None not in values else None, changes,
        "满足核心机制继续主张的必要条件")
    # Completion is counted per question after averaging its planned repeats;
    # a difference of N=1 corresponds to exactly one question, not one run.
    g1, g2 = groups.get("G1", {}), groups.get("G2", {})
    add("核心(d)：完成率下降不超过一题", compare(g2.get("completed_question_equivalents"),
        g1.get("completed_question_equivalents"), lambda a, b: a >= b - 1),
        {"G2": g2.get("completed_question_equivalents"), "G1": g1.get("completed_question_equivalents"),
         "unit": "mean completed question count across planned repetitions"}, "满足核心机制继续主张的必要条件")
    g3conditions = [compare(groups.get("G3", {}).get("mean"), g2.get("mean"), lambda a, b: a >= b),
        compare(metric("G3", "unsupported_assertion_rate"), metric("G2", "unsupported_assertion_rate"), lambda a, b: a < b),
        compare(metric("G3", "answerable_refusal_rate"), metric("G2", "answerable_refusal_rate"), lambda a, b: a <= b)]
    add("G3 保留条件", all(g3conditions) if None not in g3conditions else None,
        {"score_not_lower": g3conditions[0], "unsupported_lower": g3conditions[1], "refusal_not_higher": g3conditions[2]},
        "FAIL 时将 G3 降为可选展示功能")
    costs = costs or {}
    cheaper = None
    a, b = costs.get("G0", {}), costs.get("G2", {})
    if a.get("currency") and a.get("currency") == b.get("currency"):
        cheaper = compare(a.get("cost"), b.get("cost"), lambda x, y: x < y)
    strict_conditions = [compare(metric("G0", name), metric("G2", name),
        (lambda x, y: x <= y) if name in EVIDENCE[2:] else (lambda x, y: x >= y)) for name in (*PARAMETERS, *EVIDENCE)]
    agent_conditions = [compare(groups.get("G0", {}).get("mean"), g2.get("mean"), lambda x, y: x >= y), *strict_conditions, cheaper]
    add("Agent 必要性撤回条件", all(agent_conditions) if None not in agent_conditions else None,
        {"official_not_lower": agent_conditions[0], "strict_not_lower": strict_conditions, "cheaper": cheaper,
         "cost_sources": {"G0": a, "G2": b}}, "PASS 时撤回 Agent 必要性主张")
    add("立即停止方向：收益来源与感知归因", None,
        {"required": "审查预存答案、缓存差异、调用预算及失败是否几乎全部来自感知；无批准量化阈值"}, "待人工判定")
    add("硬件止损", None, {"required": "Pi2 OOM 频率与单次纯推理耗时证据；频繁未给出量化阈值",
                            "pure_inference_limit_s": 240}, "待人工判定并签字")
    return rows


def _sources(path: Path, sources: list) -> dict | None:
    if not path.is_file():
        sources.append({"path": str(path), "status": "missing"})
        return None
    sources.append({"path": str(path), "status": "present", "sha256": sha256_file_uncached(path)})
    return read_json(path)


def collect_run(paths, manifest, run_id, group, sources) -> dict:
    source_start = len(sources)
    if group not in RUN_IDENTITIES:
        raise ValueError("unknown planned report group")
    expected_group, expected_client = RUN_IDENTITIES[group]
    ids = manifest["task_ids"]
    directory = disk.child(paths.eval_root, run_id)
    conversion = _sources(directory / "conversion.json", sources)
    binding = manifest["preregistration"]
    if conversion is not None and (conversion["run_id"] != run_id or conversion["split"] != manifest["split"] or
        set(conversion["task_ids"]) != set(ids) or conversion.get("preregistration") != binding):
        raise ValueError("evaluation selection/registration differs from experiment")
    if conversion is not None and conversion["source"] != ("rgold" if group == "RGOLD" else "rref" if group == "RREF" else "gateway"):
        raise ValueError("evaluation source differs from planned group")
    conversion_sha = sha256_file_uncached(directory / "conversion.json") if conversion else None
    if conversion:
        from ddagent.eval.to_dora import load_run, validate_conversion

        context = load_run(Path(manifest.get("project_root", paths.event_split.parent.parent)), run_id,
            manifest["split"], paths_config=manifest.get("paths_config", "configs/paths.yaml"),
            source=conversion["source"], preregistration=(binding or {}).get("path"))
        validate_conversion(context, conversion, directory)
    variants = {}
    for variant in ("raw", "resolved"):
        path = directory / f"official_{variant}.json"
        available = _sources(path, sources)
        if available is not None and conversion is None:
            raise ValueError("official scores require conversion provenance")
        if available is not None:
            provenance = _sources(path.with_suffix(".provenance.json"), sources)
            if (provenance is None or provenance.get("conversion_sha256") != conversion_sha or
                    provenance.get("official_sha256") != sha256_file_uncached(path)):
                raise ValueError("official scores are stale; reevaluate current conversion")
        parsed = parse_official(path, ids) if available is not None else {}
        variants[variant] = {q: asdict(parsed[q]) if q in parsed else {"task_score": None} for q in ids}
    strict = _sources(directory / "strict.json", sources)
    if strict is not None:
        if (conversion is None or strict["run_id"] != run_id or strict["split"] != manifest["split"] or
            strict.get("preregistration") != binding or strict["source"] != conversion["source"] or
            strict.get("conversion_sha256") != conversion_sha or strict.get("input_fingerprint") != conversion["input_fingerprint"]):
            raise ValueError("strict evaluation provenance differs")
        rows = {r["task_id"]: r for r in strict["questions"]}
        if len(rows) != len(strict["questions"]) or set(rows) != set(ids):
            raise ValueError("strict result must retain entire planned question set")
    else:
        rows = {}
    root = paths.eval_root / "rgold_runs" if group == "RGOLD" else paths.runs_root
    attempts = {}
    call_metrics = []
    call_coverage = True
    guard_records = {q: [] if q in rows else None for q in ids}
    parity_records = {}
    for qid in ids:
        task_dir = disk.child(root, run_id, qid)
        records = []
        if task_dir.exists() and group != "RREF":
            for attempt in sorted(task_dir.iterdir(), key=lambda p: int(p.name[1:]) if p.name[1:].isdigit() else -1):
                if not attempt.is_dir() or attempt.name not in {"a1", "a2"}:
                    raise ValueError("unexpected report attempt")
                session = Session.model_validate(_sources(attempt / "session.json", sources))
                if (session.run_id, session.task_id, session.attempt_id) != (run_id, qid, attempt.name):
                    raise ValueError("session scope differs from report")
                if (session.group, session.client) != (expected_group, expected_client):
                    raise ValueError("session group/client differs from planned report group")
                replay = _sources(attempt / "replay_record.json", sources)
                selected = _sources(attempt / "preregistration_binding.json", sources) if binding else None
                if binding and selected != binding:
                    raise ValueError("attempt registration differs from report")
                if replay is not None:
                    scope = replay["scope"]
                    if (scope["run_id"], scope["task_id"], scope["attempt_id"]) != (run_id, qid, attempt.name):
                        raise ValueError("replay scope differs")
                    if scope["session"] != session.session or (replay.get("group"), replay.get("client")) != (expected_group, expected_client):
                        raise ValueError("replay group/client differs from planned report group or session")
                    if binding and replay["env"]["preregistration_sha256"] != binding["sha256"]:
                        raise ValueError("replay environment registration differs")
                    records.append({"attempt_id": attempt.name, "replay": replay, "path": str(attempt)})
                else:
                    records.append({"attempt_id": attempt.name, "replay": None, "path": str(attempt)})
                fallback_file = attempt / "fallback.json"
                if fallback_file.exists() and read_json(fallback_file).get("strategy") == "fallback_from_last_submit":
                    from ddagent.eval.steps import read_gateway

                    observed_fallback = read_gateway(attempt)
                    records[-1]["fallback_provenance"] = observed_fallback.fallback_provenance
                    for filename in ("fallback.json", "evidence/bundle.json", "runner/fallback_selection.json"):
                        provenance_file = attempt.joinpath(*filename.split("/"))
                        if provenance_file.exists():
                            _sources(provenance_file, sources)
                calls_path = attempt / "calls.jsonl"
                if calls_path.exists():
                    sources.append({"path": str(calls_path), "sha256": sha256_file_uncached(calls_path), "status": "present"})
                    call_metrics.extend(json.loads(line)["metrics"] for line in calls_path.read_text(encoding="utf-8").splitlines())
                elif replay is None or replay["counts"]["calls"]:
                    call_coverage = False
            if records and conversion and conversion["attempts"].get(qid) != records[-1]["attempt_id"]:
                raise ValueError("evaluation uses stale final attempt")
        attempts[qid] = records
        if qid in rows:
            row = rows[qid]
            missing = row["state"] == "missing_run" and not records
            if missing:
                # T14 may infer the run's group from other observed questions;
                # an entirely missing run has no such evidence. Bind only the
                # collected copy to the plan, leaving persisted strict bytes alone.
                if row.get("group") not in {"unknown", expected_group} or row.get("client") is not None:
                    raise ValueError("missing strict question group/client differs from plan")
                rows[qid] = {**row, "group": expected_group, "client": expected_client,
                             "identity_source": "plan_missing_run"}
            elif ((row.get("group"), row.get("client")) != (expected_group, expected_client) or
                  (group != "RREF" and (not records or row.get("attempt_id") != records[-1]["attempt_id"]))):
                raise ValueError("strict question group/client or attempt differs from planned report group")
        if records:
            latest = records[-1]
            if group in {"G3", "AA-G3"}:
                from ddagent.eval.steps import read_gateway

                observed = read_gateway(latest["path"])
                # Closed, durable final attempts only. A partial/open session is
                # still observable, but cannot establish a final rate/count.
                record = record_from_gateway(observed)
                if record is not None:
                    parity_records[qid] = record
            calls_file = Path(latest["path"]) / "calls.jsonl"
            if calls_file.exists():
                sources.append({"path": str(calls_file), "sha256": sha256_file_uncached(calls_file), "status": "present"})
                for call in [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]:
                    for event in call.get("guard_events", []):
                        if event["check"] in {"P2", "P3", "P4", "P5", "P6", "P7", "P8"} and event["action"] in {"reject", "rewrite"}:
                            guard_records[qid] = (guard_records[qid] or []) + [{"path": str(calls_file),
                                "run_id": run_id, "attempt_id": latest["attempt_id"], "call_id": call["call_id"], "event": event}]
    return {"run_id": run_id, "group": group, "official": variants, "strict_rows": rows,
            "conversion": conversion, "attempts": attempts, "guard_records": guard_records,
            "call_metrics": call_metrics, "call_metrics_complete": call_coverage,
            "parity_records": parity_records, "sources": sources[source_start:].copy(),
            "strict_provenance": {"path": str(directory / "strict.json"),
                "taxonomy_reference": strict.get("taxonomy_reference"), "placeholder_diagnosis": strict.get("placeholder_diagnosis"),
                "evidence_evaluation": strict.get("evidence_evaluation")} if strict else None}


def _strict_summary(runs, ids):
    rows = [r["strict_rows"][q] for r in runs for q in ids if q in r["strict_rows"]]
    summary = aggregate(rows)
    summary.update(coverage_complete=len(rows) == len(runs) * len(ids),
                   available_questions=len(rows), planned_questions=len(runs) * len(ids))
    summary["completion_rate"] = ratio(sum(r["completed"] for r in rows), len(runs) * len(ids))
    if not summary["coverage_complete"]:
        for variant in ("raw", "resolved"):
            summary[variant]["strict_par_acc"]["value"] = None
            for name in PARAMETERS[1:]:
                summary[variant][name]["value"] = None
        for name in EVIDENCE:
            summary[name]["value"] = None
    return summary


def _costs(runs, ids):
    all_records = [record for run in runs for q in ids for record in run["attempts"][q]]
    replay = [r["replay"] for r in all_records if r["replay"]]
    complete = (len(replay) == len(all_records) and all(run["attempts"][q] for run in runs for q in ids))
    def total(section, field):
        values = [r[section].get(field) for r in replay]
        return sum(values) if complete and values and all(_number(v) for v in values) else None
    currencies = {r["llm"].get("currency") for r in replay}
    currency = next(iter(currencies)) if len(currencies) == 1 else None
    metrics = [m for run in runs for m in run.get("call_metrics", [])]
    metrics_complete = complete and all(run.get("call_metrics_complete", False) for run in runs)
    def tool_time(condition):
        values = [m.get("runtime_s") for m in metrics if condition(m)]
        return sum(values) if metrics_complete and all(_number(v) for v in values) else None
    reported_cost = total("llm", "cost_estimate") if currency else None
    # The shipped price examples use 0 as an unfilled placeholder. Retain that
    # estimate for audit, but it cannot prove a free model or lower cost.
    zero_price_unknown = any(r["llm"].get("cost_estimate") == 0 and
        (r["llm"].get("prompt_tokens"), r["llm"].get("completion_tokens")) != (0, 0) for r in replay)
    return {"prompt_tokens": total("llm", "prompt_tokens"), "completion_tokens": total("llm", "completion_tokens"),
        "cost": None if zero_price_unknown else reported_cost, "reported_cost_estimate": reported_cost,
        "zero_price_unconfirmed": zero_price_unknown, "currency": currency,
        "wall_s": total("timing", "wall_s"), "tool_calls": total("counts", "calls"),
        "cache_hits": total("counts", "cache_hits"), "cold_start_tool_s": tool_time(lambda m: m.get("cold_start") and not m.get("cache_hit")),
        "hot_tool_s": tool_time(lambda m: not m.get("cold_start") and not m.get("cache_hit")),
        "cache_hit_tool_s": tool_time(lambda m: m.get("cache_hit")),
        "cold_start_wall_s": None, "hot_wall_s": None, "cache_hit_wall_s": None, "manual_interventions": None,
        "measured_attempts": len(replay), "all_attempts_included": True,
        "note": "Tool times sum measured CallMetrics.runtime_s by disjoint cold/hot/cache categories, including all attempts; session wall cannot be split and stays null; R-ref timing not comparable"}


def build_report(manifest: dict, runs: dict[str, list[dict]], *, sources=None, infra_reruns=None,
                 rgold_summary=None, faults=None) -> dict:
    ids = manifest["task_ids"]
    events = {q: item["event_id"] for q, item in manifest["public"].items()}
    stats, strict, costs = {}, {}, {}
    for group, group_runs in runs.items():
        scores = {q: [run["official"]["resolved"][q]["task_score"] for run in group_runs] for q in ids}
        raw = {q: [run["official"]["raw"][q]["task_score"] for run in group_runs] for q in ids}
        stat = group_stats(scores, ids, reps=len(group_runs))
        stat["raw"] = group_stats(raw, ids, reps=len(group_runs))
        stat["completed_question_equivalents"] = sum(bool(run["strict_rows"].get(q, {}).get("completed"))
            for run in group_runs for q in ids) / len(group_runs)
        stat["completion_rate"] = stat["completed_question_equivalents"] / len(ids)
        stat["infra_aborted"] = sum(record["replay"] is not None and record["replay"]["state"] == "infra_aborted"
            for run in group_runs for q in ids for record in run["attempts"][q])
        stats[group], strict[group], costs[group] = stat, _strict_summary(group_runs, ids), _costs(group_runs, ids)
    comparisons = {}
    for a, b in (("G2", "G1"), ("G3", "G2"), ("G0", "G2")):
        if a in stats and b in stats:
            comparisons[f"{a}-{b}"] = paired_stats(stats[a]["scores"], stats[b]["scores"], ids, events,
                seed=manifest["bootstrap_seed"], reps_a=stats[a]["reps"], reps_b=stats[b]["reps"])
    platform = build_parity(manifest, runs)
    if "AA-G3" in stats and "G3" in stats:
        aa, g3 = stats["AA-G3"]["scores"], stats["G3"]["scores"]
        comparisons["AA-G3-G3-rep1"] = paired_stats(aa, {q: [g3[q][0]] for q in ids}, ids, events,
            seed=manifest["bootstrap_seed"], reps_a=1, reps_b=1)
    guards = {q: [] for q in ids}
    for q in ids:
        records = [run["guard_records"][q] for run in runs.get("G2", []) if run["official"]["resolved"][q]["task_score"] == 1.]
        guards[q] = [r for record in records for r in record] if records and all(r is not None for r in records) else None
    complete = bool(stats) and all(g in stats and stats[g]["missing_scores"] == 0 for g in manifest["plan"]["groups"])
    judgment = decisions(stats, comparisons, strict, guards, n_tasks=len(ids), costs=costs, complete=complete)
    taxonomy = {g: dict(Counter(row.get("taxonomy", {}).get("category", "unavailable") or "correct"
        for run in group_runs for row in run["strict_rows"].values())) for g, group_runs in runs.items()}
    shadows = {g: strict[g]["shadow_violations"] for g in strict}
    environments = [{"group": group, "run_id": run["run_id"], "task_id": q, "attempt_id": rec["attempt_id"], "env": rec["replay"]["env"]}
        for group, gr in runs.items() for run in gr for q, rs in run["attempts"].items() for rec in rs if rec["replay"]]
    env_fields = sorted({key for item in environments for key in item["env"]})
    from ddagent.hashing import canonical_json

    differences = {field: [{k: item[k] for k in ("group", "run_id", "task_id", "attempt_id")} | {"value": item["env"].get(field)}
        for item in environments] for field in env_fields if len({canonical_json(item["env"].get(field)) for item in environments}) > 1}
    appendix = {"task_ids_sha256": manifest["task_ids_sha256"], "preregistration": manifest["preregistration"],
        "infra_reruns": infra_reruns or [], "unmapped_fields": (rgold_summary or {}).get("unmapped_fields", None),
        "audit_document_changes": manifest.get("warnings", []), "environment_differences": differences,
        "environment_comparison": "compared available receipts" if environments else "unavailable",
        "environment_receipts": environments,
        "missing_sources": [s for s in (sources or []) if s["status"] == "missing"],
        "notice": "Exploratory directional evidence; repetitions are not independent question/event samples; R-gold is not a perfect answer oracle",
        "sources": sources or []}
    overview = {"exp_id": manifest["exp_id"], "split": manifest["split"], "generated_at": utc_now_iso(),
        "preregistration": manifest["preregistration"], "plan_sha256": manifest["plan_sha256"],
        "n_tasks": len(ids), "n_events": len(set(events.values())), "machines": sorted({
            rec["replay"]["env"]["platform"] for gr in runs.values() for run in gr for rs in run["attempts"].values()
            for rec in rs if rec["replay"]}), "statistics_seed": manifest["bootstrap_seed"],
        "version_snapshots": [json.loads(v) for v in sorted({canonical_json(item["env"]) for item in environments})]}
    contents = [overview, stats, strict, comparisons, judgment, {"counts": taxonomy, "rgold_summary": rgold_summary},
        {"shadow_violations": shadows, "net_gain_guard_records": guards}, costs, platform,
        {"statistics": stats.get("RREF"), "strict": strict.get("RREF"),
         "runner_receipt": runs.get("RREF", [{}])[0].get("runner_receipt"),
         "notice": "official runner; wall time not comparable; retry parity Q-008"},
        {"synthetic": True, "included_in_benchmark": False, "results": faults,
         "summary": summarize_faults(faults or [])}, appendix]
    return {"schema_version": "1.0", "exp_id": manifest["exp_id"], "manifest": manifest,
        "runs": runs, "sections": [{"number": i, "title": title, "data": data} for i, (title, data) in enumerate(zip(TITLES, contents, strict=True), 1)]}


def render_markdown(report: dict) -> str:
    def cell(value):
        return (json.dumps(value, ensure_ascii=False, allow_nan=False) if isinstance(value, (dict, list)) else
                "null" if value is None else str(value)).replace("|", "\\|").replace("\n", " ")
    def table(headers, rows):
        return ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |",
                *["| " + " | ".join(cell(v) for v in row) + " |" for row in rows], ""]
    lines = [f"# Benchmark {report['exp_id']}", ""]
    for section in report["sections"]:
        lines.extend([f"## {section['number']}. {section['title']}", ""])
        data = section["data"]
        if section["number"] == 2:
            lines += ["| 组 | 官方均分 | 极差 | 稳定解决数 | pass³ | F | 完成率 | infra_aborted |",
                      "| --- | --- | --- | --- | --- | --- | --- | --- |"]
            for group, values in data.items():
                cells = [group, *[values[k] for k in ("mean", "rep_range", "stable_count", "pass3", "F", "completion_rate", "infra_aborted")]]
                lines.append("| " + " | ".join("null" if v is None else str(v) for v in cells) + " |")
            lines.append("")
        elif section["number"] == 5:
            lines += ["| 条件 | 判定 | 人工签字 |", "| --- | --- | --- |"]
            for row in data:
                lines.append(f"| {row['rule']} | {row['status']} | {row['manual_signature']} |")
            lines.append("")
        elif section["number"] == 3:
            for variant in ("raw", "resolved"):
                lines.extend([f"### {variant}", ""])
                lines.extend(table(["组", *PARAMETERS, "数据完整"],
                    [[g, *[_rate(v[variant][k]) for k in PARAMETERS], v["coverage_complete"]] for g, v in data.items()]))
            lines.extend(["### 证据与拒判", ""])
            lines.extend(table(["组", *EVIDENCE], [[g, *[_rate(v[k]) for k in EVIDENCE]] for g, v in data.items()]))
        elif section["number"] == 4:
            lines.extend(table(["比较", "净增", "b", "c", "McNemar p", "均分差", "Bootstrap 下界", "Bootstrap 上界", "事件数"],
                [[name, v["net_gain"], v["b"], v["c"], v["mcnemar_p"], v["bootstrap"]["difference"],
                    v["bootstrap"]["low"], v["bootstrap"]["high"], v["bootstrap"]["n_events"]] for name, v in data.items()]))
        elif section["number"] == 6:
            lines.extend(table(["组", "归因", "题次"], [[g, category, count] for g, counts in data["counts"].items() for category, count in counts.items()]))
        elif section["number"] == 7:
            lines.extend(table(["组", "检查编号", "shadow 次数"], [[g, check, count] for g, checks in data["shadow_violations"].items() for check, count in checks.items()]))
        elif section["number"] == 8:
            keys = ("prompt_tokens", "completion_tokens", "cost", "currency", "wall_s", "cold_start_tool_s", "hot_tool_s", "cache_hit_tool_s")
            lines.extend(table(["组", *keys], [[g, *[v[k] for k in keys]] for g, v in data.items()]))
        elif section["number"] == 9 and data.get("per_task") is not None:
            lines.extend(table(["题", "AA − G3 rep1", "AA − G3 三次均值"],
                [[q, v["versus_rep1"], v["versus_three_rep_mean"]] for q, v in data["per_task"].items()]))
        elif section["number"] == 10 and data.get("statistics") is not None:
            lines.extend(table(["官方均分", "题数", "完成率"], [[data["statistics"][k] for k in ("mean", "n_tasks", "completion_rate")]]))
        elif section["number"] == 11:
            lines.extend(table(["F", "组", "模式", "不同题数", "检测召回", "期望处置召回", "实际拒绝", "改写", "误拦", "自修复", "已评分/题数"],
                [[r["scenario"], r["group"], r["mode"], r["n_distinct_questions"],
                  *[_rate(r[k]) for k in ("detection_recall", "expected_behavior_recall", "actual_rejection_rate",
                                         "rewrite_rate", "false_interception_rate", "self_repair_rate")],
                  f"{r['official_score_coverage']['numerator']}/{r['official_score_coverage']['denominator']}"]
                 for r in data["summary"]]))
        # Every detailed table and all provenance are also rendered directly
        # from the JSON. The renderer performs no statistical calculation.
        lines.extend(["```json", json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), "```", ""])
    return "\n".join(lines)


def generate_report(root: Path, exp_id: str, *, paths_config="configs/paths.yaml") -> tuple[Path, Path]:
    validate_run_id(exp_id)
    paths = project_paths(root.resolve(), paths_config)
    sources = []
    manifest_file = disk.child(paths.artifacts, f"exp_plan_{exp_id}.json")
    manifest = _sources(manifest_file, sources)
    if manifest is None or manifest["exp_id"] != exp_id:
        raise ValueError("report requires the saved complete experiment plan")
    runs = {}
    for group in manifest["plan"]["groups"]:
        runs[group] = [collect_run(paths, manifest, f"{exp_id}-{group}-rep{rep}", group, sources)
                       for rep in range(1, manifest["plan"]["reps"] + 1)]
    refs = manifest["plan"]["references"]
    for key, group, suffix in (("rgold", "RGOLD", "RGOLD"), ("rref", "RREF", "RREF"), ("agentarts_g3", "AA-G3", "AA-G3-rep1")):
        if refs[key]["enabled"]:
            runs[group] = [collect_run(paths, manifest, f"{exp_id}-{suffix}", group, sources)]
    if refs["rref"]["enabled"]:
        receipt = _sources(paths.artifacts / f"rref_{exp_id}-RREF.json", sources)
        if receipt is not None and (receipt.get("run_id") != exp_id + "-RREF" or receipt.get("split") != manifest["split"] or
            receipt.get("task_ids") != manifest["task_ids"] or receipt.get("preregistration") != manifest["preregistration"]):
            raise ValueError("R-ref runner receipt selection differs")
        runs["RREF"][0]["runner_receipt"] = receipt
    summary = _sources(paths.artifacts / f"rgold_{exp_id}-RGOLD_summary.json", sources) if refs["rgold"]["enabled"] else None
    if summary is not None:
        expected = {"split": manifest["split"], "task_ids_sha256": manifest["task_ids_sha256"],
            "event_split_sha256": manifest["event_split_sha256"],
            "public_manifest_sha256": {q: item["sha256"] for q, item in manifest["public"].items()}}
        if (summary.get("run_id") != exp_id + "-RGOLD" or summary.get("n_tasks") != len(manifest["task_ids"]) or
                any(summary.get("identity", {}).get(k) != v for k, v in expected.items())):
            raise ValueError("R-gold report summary identity differs")
        summary["unmapped_fields"] = _sources(paths.artifacts / f"rgold_{exp_id}-RGOLD_unmapped.json", sources)
    faults = collect_faults(paths.artifacts / "faults", sources)
    infra_file = paths.artifacts / "infra_reruns.jsonl"
    infra = []
    if infra_file.exists():
        sources.append({"path": str(infra_file), "status": "present", "sha256": sha256_file_uncached(infra_file)})
        infra = [row for row in [json.loads(line) for line in infra_file.read_text(encoding="utf-8").splitlines()] if row["exp_id"] == exp_id]
    report = build_report(manifest, runs, sources=sources, infra_reruns=infra, rgold_summary=summary, faults=faults)
    audit_documents = []
    if manifest["preregistration"]:
        from ddagent.prereg.selection import identity, select

        binding = manifest["preregistration"]
        selected = select(root.resolve(), paths.preregistration, binding["path"])
        if identity(root.resolve(), selected) != binding:
            raise ValueError("report registration changed since plan publication")
        registration = read_json(selected)
        for name, frozen_sha in registration["stage1"]["audit_sha256"].items():
            current = root / name
            actual_sha = sha256_file_uncached(current) if current.is_file() else None
            audit_documents.append({"path": name, "frozen_sha256": frozen_sha, "current_sha256": actual_sha,
                "changed": frozen_sha != actual_sha,
                "change_description": "manual review required" if frozen_sha != actual_sha else "unchanged",
                "manual_signature": ""})
    report["sections"][11]["data"]["audit_document_snapshots"] = audit_documents
    if refs["agentarts_g3"]["enabled"]:
        parity_file = disk.child(paths.eval_root, f"{exp_id}-AA-G3-rep1", "parity.json")
        parity_file.parent.mkdir(parents=True, exist_ok=True)
        disk.write_json(parity_file, report["sections"][8]["data"])
    output = disk.child(paths.artifacts, f"benchmark_{exp_id}.json")
    disk.write_json(output, report)
    markdown = disk.child(paths.artifacts, f"benchmark_{exp_id}.md")
    disk.write_bytes(markdown, render_markdown(read_json(output)).encode("utf-8"))
    return output, markdown
