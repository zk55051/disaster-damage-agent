"""JSON containers only; expression-shaped input never invokes Python."""

import pytest

from ddagent.agentarts.jsonpath import get_path, parse_path


@pytest.mark.parametrize("path,expected", [
    ("$", {"a": [{"b": [10, 20]}, {"b": [30]}], "空": None}),
    ("$.a[0].b[1]", 20), ("$.a[-1].b[-1]", 30), ("$.a[-2].b[-2]", 10),
    ("$.a[2]", None), ("$.a[-3]", None), ("$.a[0].b[2]", None), ("$.a.b", None),
    ("$.a[0].missing", None), ("$.空", None), ("$.空.x", None), ("$.a[0].b[0].x", None),
])
def test_paths(path, expected):
    assert get_path({"a": [{"b": [10, 20]}, {"b": [30]}], "空": None}, path) == expected


@pytest.mark.parametrize("path", ["", "a.b", "$.a.", "$..a", "$.a[*]", "$.a[+1]", "$.a[01]",
    "$.a[1:2]", "$.a['b']", "$.a[__import__('os').system('x')]", "$.a()", "$[0] trailing"])
def test_invalid_grammar(path):
    with pytest.raises(ValueError, match="invalid JSON path"):
        parse_path(path)


def test_empty_arrays_and_strings_are_not_indexable_containers():
    assert get_path([], "$[-1]") is None
    assert get_path("abc", "$[0]") is None
    assert get_path({"__class__": "literal"}, "$.__class__") == "literal"
