"""Versioned GSD and derived-vector semantics are explicit and hashed."""

import pytest

from ddagent.contracts.merge import load_overrides, merge_contracts
from ddagent.schemas.tool_contracts import Overrides
from tests.helpers.cpu_v2 import ROOT
from tests.helpers.spatial_stats_v2 import OVERRIDES


def test_optional_gsd_requirement_changes_contract_hash_and_keeps_static_signature():
    from ddagent.contracts.extract import extract_dora

    original = load_overrides(OVERRIDES)
    source = extract_dora(ROOT / "third_party/DORA")
    required = merge_contracts(source, original)
    original.tools["vec.max_polygon"].params["pixel_size_m"].require_bound_gsd = False
    optional = merge_contracts(source, original)
    assert required.contracts_sha256 != optional.contracts_sha256
    assert required.tools["vec.max_polygon"].signature_sha256 == optional.tools["vec.max_polygon"].signature_sha256


def test_v1_cannot_enable_new_gsd_requirement():
    raw = load_overrides(ROOT / "configs/tool_contracts.overrides.yaml").model_dump(mode="json")
    raw["tools"]["ras.area"]["params"]["pixel_size_m"].update(require_bound_gsd=True, only_if_frame="pixel")
    with pytest.raises(ValueError, match="extended semantics requires v2"):
        Overrides.model_validate(raw)


@pytest.mark.parametrize("parameter,updates", [("topk", {"require_bound_gsd": True}),
    ("pixel_size_m", {"only_if_frame": None}), ("vector_path", {"accepts": ["raster_mask"]})])
def test_invalid_conditional_gsd_or_vector_receipt_semantics_fail_merge(parameter, updates):
    from ddagent.contracts.extract import extract_dora

    raw = load_overrides(OVERRIDES).model_dump(mode="json")
    raw["tools"]["vec.max_polygon"]["params"][parameter].update(updates)
    with pytest.raises(ValueError):
        merge_contracts(extract_dora(ROOT / "third_party/DORA"), Overrides.model_validate(raw))
