"""Deterministic event split and proportional stratified heldout sampling (05 §2)."""

import random
from collections import defaultdict

from ddagent.timeutil import utc_now_iso


def split_inventory(rows: list[dict], source_tasks_sha256: dict, *, split_seed: int = 20261123,
                    sample_seed: int = 20261124, event_count_deviation: dict | None = None,
                    header_scope: str | None = None) -> dict:
    ids = [r["question_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate question_id in inventory")
    qualifying = sorted((r for r in rows if r["qualifying"]), key=lambda r: r["question_id"])
    if any(not isinstance(r.get("event_id"), str) or not r["event_id"].strip() for r in qualifying):
        raise ValueError("qualifying questions require an assigned event_id")
    events = sorted({r["event_id"] for r in qualifying})
    if len(events) < 3:
        raise ValueError("at least three qualifying events needed for two dev events and a holdout")
    random.Random(split_seed).shuffle(events)
    ndev = max(2, round(0.3 * len(events)))
    dev, test = sorted(events[:ndev]), sorted(events[ndev:])
    heldout = [r for r in qualifying if r["event_id"] in test]
    strata = defaultdict(list)
    for row in heldout:
        strata[f"{row['task_category_code']}|{row['post_modality'] or 'unknown'}"].append(row["question_id"])
    strata = dict(sorted(strata.items()))
    total = len(heldout)
    # Largest remainder proportional allocation; lexical ties are deterministic.
    quotas = {key: min(len(items), len(items) * 30 // total) for key, items in strata.items()}
    if total <= 30:
        quotas = {key: len(items) for key, items in strata.items()}
    else:
        ranked = sorted(strata, key=lambda k: (-(len(strata[k]) * 30 % total), k))
        for key in ranked[:30 - sum(quotas.values())]:
            quotas[key] += 1
    rng = random.Random(sample_seed)
    chosen = [item for key, items in strata.items() for item in rng.sample(items, quotas[key])]
    result = {"split_seed": split_seed, "sample_seed": sample_seed, "dev_events": dev, "test_events": test,
            "dev_task_ids": [r["question_id"] for r in qualifying if r["event_id"] in dev],
            "test_task_ids_all": sorted(r["question_id"] for r in heldout), "test_task_ids": sorted(chosen),
            "n_by_stratum": {k: {"available": len(v), "selected": quotas[k]} for k, v in strata.items()},
            "generated_at": utc_now_iso(), "source_tasks_sha256": source_tasks_sha256,
            "diagnostics": {"fewer_than_20": len(chosen) < 20, "qualifying_events": len(events),
                            "allocation": "proportional largest remainder; lexical ties"}}
    if event_count_deviation is not None:
        from ddagent.data.event_deviation import recorded_deviation

        recorded_deviation(event_count_deviation)
        result["event_count_deviation"] = event_count_deviation
    if header_scope is not None:
        if header_scope not in {"all", "qualifying"}:
            raise ValueError("header_scope must be all or qualifying")
        result["header_scope"] = header_scope
    return result
