"""Human-selected real dev/GPU gate; never selected in default development tests."""

import json
import os
from pathlib import Path

import pytest

from ddagent.pipelines.rgold import run_rgold
from ddagent.prereg.snapshot import project_paths


@pytest.mark.realdata
@pytest.mark.gpu
@pytest.mark.anyio
async def test_two_rgold_development_questions():
    ids = os.environ.get("DDA_RGOLD_DEV_TASK_IDS", "").split()
    if len(ids) != 2 or len(set(ids)) != 2:
        pytest.fail("set DDA_RGOLD_DEV_TASK_IDS to exactly two unique dev task IDs")
    report = await run_rgold("dev", os.environ.get("DDA_RGOLD_RUN_ID", "human-rgold-dev-two"),
                             True, task_ids=ids)
    assert report["completed"] and report["n_succeeded"] == 2 and report["warm_cache_complete"]
    paths = project_paths(Path.cwd())
    shadow = json.loads((paths.artifacts / "rgold_dev_shadow_report.json").read_text(encoding="utf-8"))
    assert shadow["gate_passed"] and all(n == 0 for n in shadow["counts"].values())
