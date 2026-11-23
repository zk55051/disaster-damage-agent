"""Opt-in scalar provenance setup using public synthetic metadata only."""

import json

from ddagent.data.io import json_bytes
from tests.helpers.cpu_v2 import ROOT, configure

OVERRIDES = ROOT / "configs/tool_contracts.scalar_v2.overrides.example.yaml"
CASES = json.loads((ROOT / "tests/fixtures/scalar_provenance_cases.json").read_text(encoding="utf-8"))


def setup(case):
    configure(case, OVERRIDES)
    path = case.paths.public_tasks / "dev/synthetic_0_task0.json"
    task = json.loads(path.read_text(encoding="utf-8"))
    task["metadata"]["scalar_constants"] = CASES["scalar_constants"]
    task["answer_fields"] = {"trips": "scalar_count"}
    path.write_bytes(json_bytes(task))
    return case


async def area(case, state):
    for alias, args in [("seg_building_damage", {"pre_image_path": "@in.pre_image.image_path",
                                                "post_image_path": "@in.post_image.image_path"}),
                        ("ras_area", {"mask_path": "@s0.mask_path", "classes": [3], "pixel_size_m": .3})]:
        result = await case.executor.handle_call(alias, {"session": state.session, **args})
        assert result["status"] == "ok", result
    return case.store.calls[state.session][1].raw_output["area_m2"]
