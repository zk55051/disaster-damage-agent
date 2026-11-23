"""Independent spatial statistics bundle and fabricated polygon cases."""

import json

from tests.helpers.cpu_v2 import ROOT, configure

OVERRIDES = ROOT / "configs/tool_contracts.spatial_stats_v2.overrides.example.yaml"
CASES = json.loads((ROOT / "tests/fixtures/spatial_stats_cases.json").read_text(encoding="utf-8"))["cases"]


def setup(case):
    return configure(case, OVERRIDES)


async def segment(case, state):
    result = await case.executor.handle_call("seg_building_damage", {"session": state.session,
        "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
    assert result["status"] == "ok", result
    return result["result"]["mask_path"]


async def vectorize(case, state, mask):
    result = await case.executor.handle_call("ras_vectorize", {"session": state.session,
        "mask_path": mask, "pixel_size_m": .3, "classes": [3]})
    assert result["status"] == "ok", result
    return result["result"]["vector_path"]
