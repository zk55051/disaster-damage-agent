"""Conditional result declarations are fixed, versioned and complete."""

import pytest

from ddagent.contracts.extract import extract_dora
from ddagent.contracts.merge import load_overrides, merge_contracts
from ddagent.schemas.tool_contracts import Overrides
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.vector_analysis_v2 import OVERRIDES


@pytest.mark.parametrize("name,key,value", [
    ("vec.centroid", "category", "stat"),
    ("vec.centroid", "value_outputs", ["latitude"]),
    ("vec.centroid", "vector_result", "clip"),
    ("vec.clip", "frame_check", []),
    ("vec.filter_by_area", "outputs", {}),
    ("vec.clip", "empty_notes", [{"pattern": "Empty", "semantics": "empty_input"}]),
])
def test_conditional_declarations_cannot_be_weakened(name, key, value):
    raw = load_overrides(OVERRIDES).model_dump(mode="json")
    raw["tools"][name][key] = value
    with pytest.raises(ValueError):
        merge_contracts(extract_dora(ROOT / "third_party/DORA"), Overrides.model_validate(raw))


def test_vector_modes_are_hashed_and_v2_only():
    raw = load_overrides(OVERRIDES).model_dump(mode="json")
    contracts = merge_contracts(extract_dora(ROOT / "third_party/DORA"), Overrides.model_validate(raw))
    assert len(contracts.tools) == contracts.dora_tool_limit == 23
    data = contracts.model_dump(mode="json")
    data["tools"]["vec.centroid"]["vector_result"] = None
    with pytest.raises(ValueError):
        type(contracts).model_validate(data)
    raw["version"] = 1
    raw.pop("dora_tool_limit")
    raw["initial_whitelist"] = raw["initial_whitelist"][:8]
    with pytest.raises(ValueError, match="extended semantics requires v2"):
        Overrides.model_validate(raw)
