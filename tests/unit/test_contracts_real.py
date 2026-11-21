"""Read fixed DORA source, never import it; no runtime DORA marker required."""

from pathlib import Path

import pytest

DORA = Path(__file__).resolve().parents[2] / "third_party/DORA"


@pytest.fixture(scope="module")
def real_schema():
    from ddagent.contracts.extract import extract_dora

    if not (DORA / "dora/tools/analysis.py").exists():
        pytest.skip("DORA source submodule is absent")
    return extract_dora(DORA)


def test_fixed_source_counts(real_schema):
    from collections import Counter

    assert len(real_schema.tools) == 108
    assert real_schema.dora_commit == "0463254facde24302fa4fef360975f6d1f195eee"
    assert dict(Counter(t.server for t in real_schema.tools.values())) == {
        "analysis": 41, "calculate": 15, "perception": 31, "vis": 11, "model": 2, "poi": 8,
    }


@pytest.mark.parametrize("name,params,optional", [
    ("seg.building_damage", ["pre_image_path", "post_image_path"], []),
    ("seg.building_damage_opt_sar", ["pre_image_path", "post_image_path"], []),
    ("ras.area", ["mask_path", "pixel_size_m", "classes"], ["classes"]),
    ("ras.vectorize", ["mask_path", "classes", "pixel_size_m"], ["pixel_size_m"]),
    ("vec.connected_components", ["vector_path"], []),
    ("vec.intersect", ["vector_a_path", "vector_b_path", "pixel_size_m"], ["pixel_size_m"]),
    ("vec.buffer", ["vector_path", "meter"], []),
    ("calc.div", ["a", "b"], []),
])
def test_real_signatures(real_schema, name, params, optional):
    tool = real_schema.tools[name]
    assert tool.param_order == params
    assert [p for p in params if not tool.params[p].required] == optional
    for p in optional:
        assert tool.params[p].default is None
    expected_annotations = {
        "seg.building_damage": ["str", "str"],
        "seg.building_damage_opt_sar": ["str", "str"],
        "ras.area": ["str", "float", "OptListInt"],
        "ras.vectorize": ["str", "ListInt", "float"],
        "vec.connected_components": ["str"],
        "vec.intersect": ["str", "str", "float"],
        "vec.buffer": ["str", "float"],
        "calc.div": ["float", "float"],
    }
    assert [tool.params[p].annotation for p in params] == expected_annotations[name]
    if name.startswith("seg.building_damage"):
        assert "Spatial resolution: 0.8m" in tool.description
