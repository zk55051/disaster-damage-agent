"""Independent small examples retain questions and event clustering."""

import pytest
from scipy.stats import binomtest

from ddagent.eval.stats import event_bootstrap, group_stats, mcnemar_exact, paired_stats


@pytest.mark.parametrize("b,c", [(0, 0), (0, 4), (2, 0), (7, 3), (20, 19)])
def test_mcnemar_exact_matches_binomial(b, c):
    assert mcnemar_exact(b, c) == (binomtest(b, b + c, .5).pvalue if b + c else 1.)


def test_stats_oracle_and_degenerate_event_interval():
    ids = ["t1", "t2", "t3", "t4"]
    g1 = dict(zip(ids, [[1, 1, 0], [1, 0, 0], [1, 1, 1], [0, 0, 0]], strict=True))
    g2 = dict(zip(ids, [[1, 1, 1], [1, 1, 0], [1, 1, 1], [1, 1, 0]], strict=True))
    events = dict(zip(ids, ["A", "A", "B", "B"], strict=True))
    a, b = group_stats(g1, ids), group_stats(g2, ids)
    assert a["mean"] == .5 and b["mean"] == pytest.approx(5 / 6)
    assert (a["stable_count"], b["stable_count"], a["pass3"], b["pass3"]) == (2, 4, .25, .5)
    assert a["F"] == b["F"] == pytest.approx(4 / 3)
    paired = paired_stats(g2, g1, ids, events, seed=20261127)
    assert (paired["b"], paired["c"], paired["net_gain"], paired["mcnemar_p"]) == (2, 0, 2, .5)
    assert paired["bootstrap"]["low"] == paired["bootstrap"]["high"] == pytest.approx(1 / 3)
    assert paired == paired_stats(g2, g1, ids, events, seed=20261127)


def test_missing_and_failed_never_reduce_denominator_and_one_rep_no_stability():
    stat = group_stats({"a": [1, None, 1]}, ["a", "b"])
    assert stat["mean"] == pytest.approx(1 / 3) and stat["n_tasks"] == 2
    assert stat["stable_count"] == 1 and stat["missing_scores"] == 4
    single = group_stats({"a": [1]}, ["a", "b"], reps=1)
    assert single["stable_count"] is single["pass3"] is single["F"] is None
    with pytest.raises(ValueError):
        group_stats({"a": [1, 0]}, ["a"])
    with pytest.raises(ValueError):
        group_stats({"a": [1, float("nan"), 0]}, ["a"])


def test_bootstrap_cluster_size_and_seed():
    values = {"a": .1, "b": .2, "c": .7}
    events = {"a": "one", "b": "one", "c": "two"}
    result = event_bootstrap(values, events, seed=7)
    assert result == event_bootstrap(values, events, seed=7)
    assert result["low"] <= result["difference"] <= result["high"]
    assert result["n_events"] == 2 and result["iterations"] == 10000
