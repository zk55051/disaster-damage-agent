"""这是对上游已知行为的回归测试，不是我们的期望。Only synthetic Appendix C inputs."""

import pytest

from ddagent.eval.np001 import cases

pytestmark = pytest.mark.dora


@pytest.mark.parametrize("case", cases(), ids=lambda case: case["name"])
def test_upstream_known_leniency(case):
    from dora.evaluation import metric_parameter_accuracy

    assert metric_parameter_accuracy(case["prediction"], case["gold"]) == pytest.approx(case["expected"])
