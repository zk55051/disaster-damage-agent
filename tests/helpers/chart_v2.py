"""Independent chart bundle and generated synthetic records."""

import json

from tests.helpers.cpu_v2 import ROOT, configure

OVERRIDES = ROOT / "configs/tool_contracts.chart_v2.overrides.example.yaml"
CASES = json.loads((ROOT / "tests/fixtures/chart_cases.json").read_text(encoding="utf-8"))["cases"]


def setup(case):
    return configure(case, OVERRIDES)
