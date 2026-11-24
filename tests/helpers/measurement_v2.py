"""Measurement configuration and synthetic committed geometry cases."""

import json
from pathlib import Path

from ddagent.hashing import sha256_file_uncached
from tests.helpers.cpu_v2 import ROOT, configure
from tests.helpers.spatial_stats_v2 import segment, vectorize

OVERRIDES = ROOT / "configs/tool_contracts.measurement_v2.overrides.example.yaml"


def setup(case):
    return configure(case, OVERRIDES)


async def measurement_vector(case, state, mode, *, empty=False):
    handle = await vectorize(case, state, await segment(case, state))
    record = case.store.artifacts[state.session][handle]
    # Explicit fabricated receipt for line geometry until the road producer is integrated.
    if mode == "length" or empty:
        from shapely.geometry import mapping, shape
        path = Path(record.path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if empty:
            data["features"] = []
        else:
            for feature in data["features"]:
                feature["geometry"] = mapping(shape(feature["geometry"]).boundary)
        path.write_text(json.dumps(data), encoding="utf-8")
        record.sha256 = sha256_file_uncached(path)
        record.size_bytes = path.stat().st_size
        record.feature_count = len(data["features"])
        record.valid_empty = empty
    return handle
