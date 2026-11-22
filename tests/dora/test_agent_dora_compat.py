"""Each copied helper against the genuine pinned DORA CPU implementation."""

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ddagent.agent import dora_compat as ours

pytestmark = pytest.mark.dora


@pytest.fixture(scope="module")
def original():
    # langgraph is absent on W. Execute the original three pure definitions
    # byte-for-byte from the pinned file, without importing its heavy runner.
    # No stub modules, edits to DORA, or reimplementations of its functions.
    import dora.agent
    source = Path(dora.agent.__file__).parent / "runner.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    names = {"message_text", "_parse_json_object", "extract_answer"}
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in nodes} == names
    namespace = {"json": json, "Any": Any, "List": list}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), namespace)
    return SimpleNamespace(**{name: namespace[name] for name in names})


def test_prompt_functions_and_type_table():
    from dora.agent import prompts
    assert ours._TYPE_DISPLAY == prompts._TYPE_DISPLAY
    for name in ["seg.building_damage", "calc.div", "a_b.c", "", None, 12]:
        assert ours.to_model_tool_name(name) == prompts.to_model_tool_name(name)
    for fields, formats in [({}, None), ({"a": "ignore"}, {}), (
        {"a_pct": "ratio_pct", "a_ratio": "ratio_pct", "a_share": "ratio_pct", "a_fraction": "ratio_pct",
         "a_percent": "ratio_pct", "a_percentage": "ratio_pct", "other": "ratio_pct", "unknown": "other",
         **{name: name for name in ours._TYPE_DISPLAY}}, {"scalar_dict": "keys x,y"})]:
        assert ours.answer_fields_hint(fields, formats) == prompts.answer_fields_hint(fields, formats)


@pytest.mark.parametrize("content", [None, "", "中文", 12, [], ["a", "", {"text": "b"}],
    [{"content": "c"}, {"value": None}, {"other": "中文"}, 2], [{"text": "t", "content": "unused"}]])
def test_message_text(content, original):
    assert ours.message_text(content) == original.message_text(content)


@pytest.mark.parametrize("text", ["", "{}", "[]", "null", "1", '{"a":1}', "prefix {\"a\":2} suffix",
                                  '{"a": }', '{"a":1} then {"b":2}'])
def test_parse_json_object(text, original):
    assert ours._parse_json_object(text) == original._parse_json_object(text)


@pytest.mark.parametrize("messages", [
    [], [("tool", '<Answer>{"wrong":1}</Answer>')],
    [("ai", '{"a":1}'), ("tool", '{"wrong":2}')],
    [("ai", '<Answer>{"a":1}</Answer>'), ("ai", "later untagged"), ("tool", '<Answer>{"wrong":1}</Answer>')],
    [("ai", '<Answer>{"a":1}</Answer>'), ("ai", '<Answer>{"a":2}</Answer>')],
    [("ai", '<Answer>malformed</Answer>')], [("ai", ""), ("human", "ignore")],
    [("ai", [{"text": '<Answer>{"a":3}</Answer>'}])],
])
def test_extract_answer(messages, original):
    values = [SimpleNamespace(type=role, content=content) for role, content in messages]
    assert ours.extract_answer(values) == original.extract_answer(values)
