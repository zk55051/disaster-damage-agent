"""AST-only signatures: execution traps, defaults, ordering and ambiguous names."""

import hashlib
import json
from pathlib import Path

import pytest

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/fake_dora_tools/analysis.py"


def test_extract_preserves_signature_and_decorator_source():
    from ddagent.contracts.extract import extract_module

    tools = extract_module(FIXTURE, source_path="dora/tools/analysis.py")
    tool = tools["fake.measure"]
    assert tool.server == "analysis" and tool.function == "measure"
    assert tool.alias == "fake_measure"
    assert tool.description == "  Original description.\n第二行  "
    assert tool.source == "dora/tools/analysis.py#L7-L11"
    assert tool.param_order == ["image_path", "classes", "scale", "options", "factory"]
    assert tool.params["image_path"].annotation == "Annotated[str, 'Path input']"
    assert tool.params["image_path"].required
    assert tool.params["image_path"].default_source == "missing"
    assert tool.params["classes"].default is None and not tool.params["classes"].required
    assert tool.params["classes"].default_source == "literal"
    assert tool.params["scale"].default == 0.3
    assert tool.params["options"].default == {"active": True}
    assert tool.params["factory"].default == "make_default()"
    assert tool.params["factory"].default_source == "source"
    payload = {"param_order": tool.param_order,
               "params": {key: val.model_dump(mode="json") for key, val in tool.params.items()}}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert tool.signature_sha256 == hashlib.sha256(encoded).hexdigest()


def test_async_and_all_parameter_kinds():
    from ddagent.contracts.extract import extract_module

    tool = extract_module(FIXTURE)["fake.async"]
    assert tool.function == "other" and tool.source.endswith("#L13-L16")
    assert tool.param_order == ["a", "items", "flag", "required_kw", "extras"]
    assert [tool.params[p].parameter_kind for p in tool.param_order] == [
        "positional_only", "var_positional", "keyword_only", "keyword_only", "var_keyword",
    ]
    assert [tool.params[p].required for p in tool.param_order] == [True, False, False, True, False]


@pytest.mark.parametrize("names,match", [
    (["a.b", "a.b"], "duplicate tool"),
    (["a.b_c", "a_b.c"], "alias collision"),
])
def test_reject_duplicate_names_and_aliases(tmp_path, names, match):
    from ddagent.contracts.extract import extract_module

    path = tmp_path / "analysis.py"
    path.write_text("\n".join(
        f'@mcp.tool(name={name!r}, description="test")\ndef f{i}(): pass'
        for i, name in enumerate(names)), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        extract_module(path)


@pytest.mark.parametrize("metadata", ["name=make_name(), description='x'", "name='a.b', description=f'{x}'"])
def test_dynamic_metadata_is_rejected_without_evaluation(tmp_path, metadata):
    from ddagent.contracts.extract import extract_module

    path = tmp_path / "analysis.py"
    path.write_text(f"@mcp.tool({metadata})\ndef f(): pass\n", encoding="utf-8")
    with pytest.raises(ValueError, match="literal string"):
        extract_module(path)


def test_aggregate_reports_count_and_cross_module_collisions(tmp_path):
    from ddagent.contracts.extract import SERVERS, extract_dora

    folder = tmp_path / "dora/tools"
    folder.mkdir(parents=True)
    for server in SERVERS:
        (folder / f"{server}.py").write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match=r"108.*analysis=0.*calculate=0"):
        extract_dora(tmp_path, dora_commit="a" * 40)
    for server in SERVERS[:2]:
        (folder / f"{server}.py").write_text(
            '@mcp.tool(name="a.b", description="x")\ndef f(): pass\n', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate tool"):
        extract_dora(tmp_path, dora_commit="a" * 40)
