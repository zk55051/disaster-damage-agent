"""Explicit measure declarations are required on the opt-in 25-tool surface."""

import pytest

from ddagent.contracts.extract import extract_dora
from ddagent.contracts.merge import load_overrides, merge_contracts
from ddagent.schemas.tool_contracts import Overrides
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.measurement_v2 import OVERRIDES


@pytest.mark.parametrize("field,value", [
    ("measurement", None), ("measurement", "length"), ("category", "calc"), ("outputs", {}),
    ("outputs", {"table_path": {"kind": "vector"}}), ("value_outputs", ["count"]), ("cacheable", True)
])
def test_measurement_modes_bind_schema_to_fixed_function(field, value):
    raw = load_overrides(OVERRIDES).model_dump(mode="json")
    raw["tools"]["vec.perimeter"][field] = value
    with pytest.raises(ValueError, match="measurement table semantics"):
        merge_contracts(extract_dora(ROOT / "third_party/DORA"), Overrides.model_validate(raw))


def test_measurement_bundle_adds_exactly_two_tools():
    from tests.helpers.vector_analysis_v2 import OVERRIDES as previous
    schema = extract_dora(ROOT / "third_party/DORA")
    old = merge_contracts(schema, load_overrides(previous))
    current = merge_contracts(schema, load_overrides(OVERRIDES))
    assert set(current.tools) - set(old.tools) == {"vec.length", "vec.perimeter"}
    assert current.dora_tool_limit == len(current.tools) == 25
    assert all(current.tools[key] == spec for key, spec in old.tools.items())
