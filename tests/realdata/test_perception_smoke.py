"""Human-run only, explicitly select gpu+realdata and supply a dev task ID."""

import os
from pathlib import Path

import pytest

from ddagent.pipelines.smoke import run_smoke


@pytest.mark.gpu
@pytest.mark.realdata
@pytest.mark.anyio
async def test_perception_smoke(tmp_path):
    task_id = os.environ.get("DDA_SMOKE_TASK_ID")
    if not task_id:
        pytest.fail("set DDA_SMOKE_TASK_ID to a split.dev question before running this real GPU test")
    report = await run_smoke(Path.cwd(), task_id, runs=2, out=tmp_path / "perception_smoke.json")
    assert report["summary"]["all_ok"] and len(report["runs"]) == 2
    assert all(not r["stub"] and r["mask_valid"] and r["mask_sha256"] for r in report["runs"])
