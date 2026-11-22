"""Validate semantic references and provenance before producing usable contracts."""

import copy
import hashlib
import json
from pathlib import Path

import pytest
import yaml

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/fake_dora_tools/analysis.py"
GATEWAY = ["meta_inspect_scene", "ledger_list_artifacts", "task_submit_answer", "task_open"]


@pytest.fixture
def schema():
    from ddagent.contracts.extract import extract_module
    from ddagent.schemas.tool_contracts import DoraToolsSchema

    return DoraToolsSchema(dora_commit="a" * 40, tools=extract_module(FIXTURE))


@pytest.fixture
def raw_overrides():
    return {
        "version": 1, "initial_whitelist": ["fake.measure"], "gateway_tools": GATEWAY,
        "global_empty_notes": [{"pattern": "global empty", "semantics": "missing_input"}],
        "tools": {"fake.measure": {
            "category": "stat", "cacheable": True,
            "params": {"image_path": {"kind": "image_in", "role": "pre"},
                       "classes": {"kind": "classes", "schema_from": "image_path"},
                       "scale": {"kind": "gsd", "bind_from": "image_path"}},
            "modality": {"image_path": ["optical"]}, "same_shape": [],
            "outputs": {"mask_path": {"kind": "raster_mask", "grid_from": "image_path",
                                      "class_schema_key": "classes", "georef": "never"}},
            "value_outputs": ["count"], "warn_keys": ["vector_error"],
            "empty_notes": [{"pattern": "tool empty", "semantics": "empty_input"}],
        }},
    }


def merge(schema, raw, whitelist=None):
    from ddagent.contracts.merge import merge_contracts
    from ddagent.schemas.tool_contracts import Overrides

    return merge_contracts(schema, Overrides.model_validate(raw), whitelist)


def test_initial_bundle_queries_roundtrip_and_independent_hash(tmp_path, schema, raw_overrides):
    from ddagent.contracts.loader import load_contracts

    bundle = merge(schema, raw_overrides)
    assert bundle.whitelist_source == "initial" and bundle.whitelist is None
    assert bundle.warnings and len(bundle.tools) == 1
    assert bundle.alias_to_dotted == {"fake_measure": "fake.measure"}
    assert bundle.dotted_to_alias == {"fake.measure": "fake_measure"}
    assert bundle.param_kind("fake_measure", "image_path") == "image_in"
    assert bundle.param_kind("fake.measure", "factory") is None
    assert bundle.path_params("fake.measure") == ["image_path"]
    assert bundle.outputs("fake_measure")["mask_path"].grid_from == "image_path"
    assert bundle.category("fake.measure") == "stat"
    assert bundle.is_cacheable("fake_measure") is True
    assert [note.pattern for note in bundle.empty_notes("fake_measure")] == ["tool empty", "global empty"]
    data = bundle.model_dump(mode="json")
    digest = data.pop("contracts_sha256")
    independent = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                           ensure_ascii=False).encode()).hexdigest()
    assert digest == independent
    path = tmp_path / "contracts.json"
    path.write_text(bundle.model_dump_json(), encoding="utf-8")
    loaded = load_contracts(path)
    assert loaded.model_dump() == bundle.model_dump()
    with pytest.raises(KeyError):
        loaded.category("unknown.tool")
    with pytest.raises(KeyError):
        loaded.param_kind("fake.measure", "typo")


def test_formal_whitelist_preserves_source_without_export_timestamp(schema, raw_overrides):
    from ddagent.schemas.tool_contracts import Whitelist

    whitelist = Whitelist(tools=["fake.measure"], source="synthetic inventory",
                          approved_by="reviewer", generated_at="2026-11-21T00:00:00Z")
    first = merge(schema, raw_overrides, whitelist)
    second = merge(schema, raw_overrides, whitelist)
    assert first.whitelist_source == "formal" and first.whitelist == whitelist
    assert first.warnings == []
    assert first.model_dump_json() == second.model_dump_json()


@pytest.mark.parametrize("case,match", [
    ("unknown_tool", "unknown tool"), ("unknown_param", "unknown parameter"),
    ("missing_override", "overrides"), ("path_kind", "path.*kind"),
    ("annotation_path", "path.*kind"), ("missing_bind", "bind_from"),
    ("wrong_bind", "bind_from"), ("missing_schema", "schema_from"),
    ("wrong_schema", "schema_from"), ("unknown_modality", "unknown parameter"),
    ("unknown_pair", "unknown parameter"), ("unknown_output_ref", "unknown parameter"),
    ("unknown_field", "Extra inputs"), ("invalid_kind", "kind"),
    ("duplicate_whitelist", "duplicate"), ("gateway_names", "gateway_tools"),
    ("unknown_unselected_param", "unknown parameter"),
])
def test_reject_invalid_overrides(schema, raw_overrides, case, match):
    raw = copy.deepcopy(raw_overrides)
    tool = raw["tools"]["fake.measure"]
    if case == "unknown_tool":
        raw["tools"]["unknown.tool"] = {"category": "calc"}
    elif case == "unknown_param":
        tool["params"]["typo"] = {"kind": "string"}
    elif case == "missing_override":
        raw["initial_whitelist"] = ["fake.async"]
    elif case == "path_kind":
        del tool["params"]["image_path"]["kind"]
    elif case == "annotation_path":
        # 'image_path' is renamed but its Annotated Path input still requires a kind.
        data = schema.model_dump()
        t = data["tools"]["fake.measure"]
        t["params"]["image"] = t["params"].pop("image_path")
        t["param_order"][0] = "image"
        from ddagent.hashing import canonical_json, sha256_text
        from ddagent.schemas.tool_contracts import DoraToolsSchema

        t["signature_sha256"] = sha256_text(canonical_json({"params": t["params"], "param_order": t["param_order"]}))
        schema = DoraToolsSchema.model_validate(data)
        tool["params"] = {}
        tool["modality"] = {}
        tool["outputs"] = {}
    elif case in ("missing_bind", "wrong_bind"):
        if case == "missing_bind":
            del tool["params"]["scale"]["bind_from"]
        else:
            tool["params"]["scale"]["bind_from"] = "classes"
    elif case in ("missing_schema", "wrong_schema"):
        if case == "missing_schema":
            del tool["params"]["classes"]["schema_from"]
        else:
            tool["params"]["classes"]["schema_from"] = "scale"
    elif case == "unknown_modality":
        tool["modality"]["typo"] = ["optical"]
    elif case == "unknown_pair":
        tool["same_shape"] = [["image_path", "typo"]]
    elif case == "unknown_output_ref":
        tool["outputs"]["mask_path"]["grid_from"] = "typo"
    elif case == "unknown_field":
        tool["typo"] = True
    elif case == "invalid_kind":
        tool["params"]["scale"]["kind"] = "typo"
    elif case == "duplicate_whitelist":
        raw["initial_whitelist"] *= 2
    elif case == "gateway_names":
        raw["gateway_tools"] = []
    elif case == "unknown_unselected_param":
        raw["tools"]["fake.async"] = {"category": "calc", "params": {"typo": {"kind": "number"}}}
    with pytest.raises(ValueError, match=match):
        merge(schema, raw)


@pytest.mark.parametrize("count,allowed", [(11, True), (12, False)])
def test_quota_includes_all_four_gateway_tools(schema, raw_overrides, count, allowed):
    from ddagent.schemas.tool_contracts import DoraToolsSchema

    data = schema.model_dump()
    template = data["tools"]["fake.async"]
    data["tools"] = {}
    raw_overrides["tools"] = {}
    for i in range(count):
        name = f"calc.synthetic{i}"
        tool = copy.deepcopy(template)
        tool["alias"] = name.replace(".", "_")
        data["tools"][name] = tool
        raw_overrides["tools"][name] = {"category": "calc"}
    raw_overrides["initial_whitelist"] = list(data["tools"])
    schema = DoraToolsSchema.model_validate(data)
    if allowed:
        assert len(merge(schema, raw_overrides).tools) == 11
    else:
        with pytest.raises(ValueError, match="15"):
            merge(schema, raw_overrides)


@pytest.mark.parametrize("tamper", ["hash", "alias", "signature", "provenance"])
def test_loader_rejects_tampered_bundle(tmp_path, schema, raw_overrides, tamper):
    from ddagent.contracts.loader import load_contracts

    data = merge(schema, raw_overrides).model_dump(mode="json")
    if tamper == "hash":
        data["tools"]["fake.measure"]["category"] = "calc"
    elif tamper == "alias":
        data["tools"]["fake.measure"]["alias"] = "wrong"
    elif tamper == "signature":
        data["tools"]["fake.measure"]["params"]["scale"]["default"] = 42
    else:
        data["whitelist_source"] = "formal"
    if tamper != "hash":
        # Keep the outer hash valid so nested integrity/provenance checks must catch this.
        body = {key: value for key, value in data.items() if key != "contracts_sha256"}
        data["contracts_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_contracts(path)


def test_file_models_reject_malformed_and_duplicate_yaml(tmp_path, raw_overrides):
    from ddagent.contracts.merge import load_overrides, load_whitelist

    path = tmp_path / "overrides.yaml"
    path.write_text(yaml.safe_dump(raw_overrides), encoding="utf-8")
    assert load_overrides(path).tools["fake.measure"].category == "stat"
    path.write_text("version: 1\nversion: 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_overrides(path)
    path.write_text("[", encoding="utf-8")
    with pytest.raises(ValueError, match="YAML"):
        load_overrides(path)
    path.write_text('{"tools":["fake.measure"],"source":"s"}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_whitelist(path)


def test_q005_exceptions_are_explicit_hashed_and_tool_specific():
    from ddagent.contracts.extract import extract_dora
    from ddagent.contracts.merge import load_overrides, merge_contracts
    from ddagent.schemas.tool_contracts import Overrides

    repo = Path(__file__).resolve().parents[2]
    schema = extract_dora(repo / "third_party/DORA")
    raw = load_overrides(repo / "configs/tool_contracts.overrides.yaml").model_dump(mode="json")
    expected = {"ras.vectorize": {"total_area_m2": "vectorize_empty_area"},
                "vec.intersect": {"intersection_area_m2": "intersect_uncomputable_area"},
                "vec.buffer": {"distance_input_m": "buffer_empty_distance"}}
    bundle = merge_contracts(schema, Overrides.model_validate(raw))
    for tool, rules in expected.items():
        assert bundle.tools[tool].output_exceptions == rules
        assert set(rules) <= set(bundle.tools[tool].value_outputs)
    bad = copy.deepcopy(raw)
    bad["tools"]["ras.area"]["output_exceptions"] = {"area_m2": "vectorize_empty_area"}
    with pytest.raises(ValueError, match="exception"):
        merge_contracts(schema, Overrides.model_validate(bad))
    bad = copy.deepcopy(raw)
    bad["tools"]["ras.vectorize"]["output_exceptions"]["total_area_m2"] = "intersect_uncomputable_area"
    with pytest.raises(ValueError, match="exception"):
        merge_contracts(schema, Overrides.model_validate(bad))
    del raw["tools"]["ras.vectorize"]["output_exceptions"]
    assert merge_contracts(schema, Overrides.model_validate(raw)).contracts_sha256 != bundle.contracts_sha256
