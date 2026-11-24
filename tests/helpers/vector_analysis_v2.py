"""Versioned vector surface, using copied synthetic fixture resources only."""

from tests.helpers.cpu_v2 import ROOT, configure

OVERRIDES = ROOT / "configs/tool_contracts.vector_analysis_v2.overrides.example.yaml"


def setup(case):
    return configure(case, OVERRIDES)
