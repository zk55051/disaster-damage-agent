"""Frozen-question denominators and event-cluster paired inference (04 §8)."""

import math
import random
from fractions import Fraction
from itertools import combinations


def mean(values) -> float | None:
    values = list(values)
    return math.fsum(values) / len(values) if values else None


def complete_scores(scores: dict, task_ids: list[str], reps: int = 3) -> dict[str, list[float]]:
    if type(reps) is not int or reps < 1 or not task_ids or len(task_ids) != len(set(task_ids)) or set(scores) - set(task_ids):
        raise ValueError("invalid frozen score selection")
    completed = {}
    for qid in task_ids:
        row = scores.get(qid, [None] * reps)
        if not isinstance(row, (tuple, list)) or len(row) != reps:
            raise ValueError("scores must retain every planned repetition")
        values = []
        for value in row:
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or
                                      not math.isfinite(value) or not 0 <= value <= 1):
                raise ValueError("scores must be finite in [0,1] or missing")
            values.append(float(value) if value is not None else 0.)
        completed[qid] = values
    return completed


def group_stats(scores: dict, task_ids: list[str], *, reps: int = 3) -> dict:
    rows = complete_scores(scores, task_ids, reps)
    solved = {qid: [v == 1. for v in row] for qid, row in rows.items()}
    per_rep = [mean(row[r] for row in rows.values()) for r in range(reps)]
    stable = {qid: sum(row) >= 2 for qid, row in solved.items()} if reps == 3 else None
    pairs = list(combinations(range(reps), 2))
    flips = [sum(row[a] != row[b] for row in solved.values()) for a, b in pairs]
    return {"n_tasks": len(task_ids), "reps": reps, "scores": rows, "solved": solved,
            "rep_means": per_rep, "mean": mean(per_rep), "rep_range": max(per_rep) - min(per_rep),
            "stable": stable, "stable_count": sum(stable.values()) if stable is not None else None,
            "pass3": sum(all(row) for row in solved.values()) / len(task_ids) if reps == 3 else None,
            "F": mean(flips) if reps == 3 else None,
            "missing_scores": sum(v is None for q in task_ids for v in scores.get(q, [None] * reps)),
            "denominator": "frozen questions; all planned repetitions; missing/failed score=0"}


def mcnemar_exact(b: int, c: int) -> float:
    if type(b) is not int or type(c) is not int or min(b, c) < 0:
        raise ValueError("discordant counts must be nonnegative integers")
    if not b + c:
        return 1.
    from scipy.stats import binomtest

    return float(binomtest(b, b + c, .5).pvalue)


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = math.floor(position)
    return ordered[lower] + (ordered[math.ceil(position)] - ordered[lower]) * (position - lower)


def event_bootstrap(differences: dict[str, float], event_by_task: dict[str, str], *, seed: int,
                    iterations: int = 10000) -> dict:
    if (not differences or set(differences) != set(event_by_task) or type(seed) is not int or
            type(iterations) is not int or iterations != 10000):
        raise ValueError("event bootstrap requires complete selection, integer seed and 10000 samples")
    clusters = {}
    for qid, difference in differences.items():
        if not isinstance(event_by_task[qid], str) or not event_by_task[qid] or not math.isfinite(difference):
            raise ValueError("invalid event/difference")
        clusters.setdefault(event_by_task[qid], []).append(difference)
    events = sorted(clusters)
    rng = random.Random(seed)
    draws = []
    for _ in range(iterations):
        sampled = [events[rng.randrange(len(events))] for _ in events]
        draws.append(mean(value for event in sampled for value in clusters[event]))
    return {"difference": mean(differences.values()), "low": _percentile(draws, .025),
            "high": _percentile(draws, .975), "iterations": iterations, "seed": seed,
            "n_events": len(events), "n_tasks": len(differences), "unit": "event", "paired": True}


def paired_stats(a: dict, b: dict, task_ids: list[str], event_by_task: dict[str, str], *, seed: int,
                 reps_a=3, reps_b=3) -> dict:
    sa, sb = group_stats(a, task_ids, reps=reps_a), group_stats(b, task_ids, reps=reps_b)
    gains, losses = None, None
    if reps_a == reps_b == 3:
        gains = [q for q in task_ids if sa["stable"][q] and not sb["stable"][q]]
        losses = [q for q in task_ids if sb["stable"][q] and not sa["stable"][q]]
    # Subtract before converting to float: equal rational event effects must
    # not acquire artificial interval width from 1 - (2 / 3) cancellation.
    differences = {q: float(sum(Fraction(str(v)) for v in sa["scores"][q]) / reps_a -
                            sum(Fraction(str(v)) for v in sb["scores"][q]) / reps_b) for q in task_ids}
    return {"b": len(gains) if gains is not None else None, "c": len(losses) if losses is not None else None,
            "net_gain": len(gains) - len(losses) if gains is not None else None,
            "gained_tasks": gains, "lost_tasks": losses,
            "mcnemar_p": mcnemar_exact(len(gains), len(losses)) if gains is not None else None,
            "bootstrap": event_bootstrap(differences, event_by_task, seed=seed),
            "per_task_difference": differences, "reps_a": reps_a, "reps_b": reps_b}
