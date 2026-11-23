"""Independent coordinate bundle; all resources are copied synthetic fixtures."""

from tests.helpers.cpu_v2 import ROOT, configure

OVERRIDES = ROOT / "configs/tool_contracts.coordinate_v2.overrides.example.yaml"


def setup(case):
    return configure(case, OVERRIDES)
