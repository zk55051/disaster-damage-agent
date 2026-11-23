"""Coordinate declarations cannot imply a source, axis or trusted world frame."""

import pytest

from ddagent.contracts.extract import extract_dora
from ddagent.contracts.merge import load_overrides, merge_contracts
from ddagent.schemas.tool_contracts import Overrides
from tests.helpers.coordinate_v2 import OVERRIDES
from tests.helpers.cpu_v2 import ROOT


@pytest.mark.parametrize("tool,param,updates", [
    ("ras.sample_point", "row", {"pixel_axis": None}),
    ("ras.sample_point", "row", {"bind_from": "col"}),
    ("ras.sample_point", "col", {"pixel_axis": "row"}),
    ("ras.sample_point", "image_path", {"accepts": ["raster_mask"]}),
    ("vec.pixel_to_world", "raster_path", {"require_georeferenced": False}),
    ("vec.pixel_to_world", "pixel_col", {"require_georeferenced": True}),
])
def test_incomplete_coordinate_contract_fails(tool, param, updates):
    raw = load_overrides(OVERRIDES).model_dump(mode="json")
    raw["tools"][tool]["params"][param].update(updates)
    with pytest.raises(ValueError):
        merge_contracts(extract_dora(ROOT / "third_party/DORA"), Overrides.model_validate(raw))


def test_coordinate_declarations_are_v2_only_and_hashed():
    raw = load_overrides(ROOT / "configs/tool_contracts.overrides.yaml").model_dump(mode="json")
    raw["tools"]["ras.area"]["params"]["mask_path"]["kind"] = "raster_source"
    with pytest.raises(ValueError, match="extended semantics requires v2"):
        Overrides.model_validate(raw)
    contract = merge_contracts(extract_dora(ROOT / "third_party/DORA"), load_overrides(OVERRIDES))
    assert len(contract.tools) == contract.dora_tool_limit == 20
    assert contract.tools["ras.sample_point"].coordinate_result == "sample_point"
    assert contract.path_params("vec.pixel_to_world") == ["raster_path"]
    data = contract.model_dump(mode="json")
    data["tools"]["ras.sample_point"]["coordinate_result"] = None
    with pytest.raises(ValueError):
        type(contract).model_validate(data)
