"""Pinned DORA CPU prompt compatibility; no benchmark/task reads."""

import pytest

from ddagent.agent.dora_compat import answer_fields_hint

pytestmark = pytest.mark.dora


@pytest.mark.parametrize("fields,formats", [({}, {}), ({"x": "ignore"}, None),
    ({"n": "scalar_count", "x": "scalar_dict", "y": "polygon_iou"}, {"x": "keys a, b"}),
    ({"damage_pct": "ratio_pct", "damage_share": "ratio_pct", "damage": "ratio_pct", "x": "unknown"}, {})])
def test_answer_fields_hint_matches_dora(fields, formats):
    from dora.agent.prompts import answer_fields_hint as original
    assert answer_fields_hint(fields, formats) == original(fields, formats)
