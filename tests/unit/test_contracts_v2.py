"""Explicit extension quotas preserve old hashes and require separate publication."""

import copy
import json
import subprocess
import sys

import pytest

from ddagent.contracts.export import export_contracts
from ddagent.contracts.extract import extract_dora
from ddagent.contracts.loader import load_contracts
from ddagent.contracts.merge import load_overrides, merge_contracts
from ddagent.hashing import canonical_json, sha256_text
from ddagent.schemas.tool_contracts import ContractsDocument, Overrides
from tests.helpers.cpu_v2 import OVERRIDES, ROOT, SCALAR_TOOLS, contracts


def test_legacy_contract_roundtrip_is_byte_identical():
    original = ROOT / "configs/tool_contracts.json"
    loaded = load_contracts(original)
    rebuilt = merge_contracts(extract_dora(ROOT / "third_party/DORA"),
                              load_overrides(ROOT / "configs/tool_contracts.overrides.yaml"))
    assert canonical_json(loaded.model_dump(mode="json")) + "\n" == original.read_text(encoding="utf-8")
    assert rebuilt == loaded and "dora_tool_limit" not in loaded.model_dump()


def test_v2_explicit_limit_is_hashed_and_references_only_reviewed_tools():
    bundle = contracts()
    assert bundle.version == 2 and bundle.dora_tool_limit == 15 and len(bundle.tools) == 15
    assert SCALAR_TOOLS <= bundle.tools.keys()
    assert bundle.whitelist_source == "initial" and bundle.whitelist is None
    body = bundle.model_dump(mode="json", exclude={"contracts_sha256"})
    assert sha256_text(canonical_json(body)) == bundle.contracts_sha256
    changed = copy.deepcopy(body)
    changed["dora_tool_limit"] = 16
    with pytest.raises(ValueError, match="contracts_sha256 mismatch"):
        ContractsDocument.model_validate({**changed, "contracts_sha256": bundle.contracts_sha256})


@pytest.mark.parametrize("limit", [None, 0, 14, 63, True])
def test_v2_missing_invalid_or_insufficient_limit_fails_closed(limit):
    data = load_overrides(OVERRIDES).model_dump(mode="json")
    if limit is None:
        del data["dora_tool_limit"]
    else:
        data["dora_tool_limit"] = limit
    with pytest.raises(ValueError):
        Overrides.model_validate(data)


@pytest.mark.parametrize("limit", [None, 15])
def test_v1_refuses_even_null_extension_fields(limit):
    data = load_overrides(ROOT / "configs/tool_contracts.overrides.yaml").model_dump(mode="json")
    with pytest.raises(ValueError, match="v1"):
        Overrides.model_validate({**data, "dora_tool_limit": limit})


def test_v2_export_cannot_overwrite_legacy_and_is_deterministic(tmp_path):
    before = (ROOT / "configs/tool_contracts.json").read_bytes()
    with pytest.raises(ValueError, match="separate"):
        export_contracts(ROOT, overrides_path=OVERRIDES)
    with pytest.raises(ValueError, match="separate"):
        export_contracts(ROOT, overrides_path=OVERRIDES, output_dir=ROOT / "configs")
    output = tmp_path / "v2"
    _, bundle = export_contracts(ROOT, overrides_path=OVERRIDES, output_dir=output)
    first = (output / "tool_contracts.json").read_bytes()
    export_contracts(ROOT, overrides_path=OVERRIDES, output_dir=output)
    assert first == (output / "tool_contracts.json").read_bytes()
    assert load_contracts(output / "tool_contracts.json") == bundle
    assert json.loads(first)["version"] == 2
    assert (ROOT / "configs/tool_contracts.json").read_bytes() == before


def test_invalid_inventory_limit_rejected_before_config_or_data_reads(tmp_path):
    result = subprocess.run([sys.executable, "-B", "-m", "ddagent", "data", "inventory",
                             "--dora-tool-limit", "0"], cwd=tmp_path, capture_output=True, text=True,
                            encoding="utf-8", timeout=30)
    assert result.returncode == 2 and "invalid choice" in result.stderr
    assert not list(tmp_path.iterdir())
