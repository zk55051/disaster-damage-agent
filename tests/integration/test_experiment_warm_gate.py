"""The orchestrator consumes authenticated cache bytes, not a completion flag."""

import copy
from pathlib import Path

import httpx
import pytest

from ddagent.config import load_exp_plan, load_paths
from ddagent.data.io import json_bytes
from ddagent.experiments.orchestrator import gates, isolation_identity, warm_gate
from tests.integration.test_rgold import execute, setup

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.anyio


async def test_complete_identity_receipts_and_changed_image_rejected(gateway_case, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    c = gateway_case
    root = setup(c)
    summary = await execute(root, run="warm-RGOLD")
    paths = load_paths(root / "paths.yaml")
    manifest = {"exp_id": "warm", "split": "dev", "task_ids": ["synthetic_0_task0"],
        "task_ids_sha256": summary["identity"]["task_ids_sha256"],
        "event_split_sha256": summary["identity"]["event_split_sha256"],
        "public": {q: {"sha256": sha} for q, sha in summary["identity"]["public_manifest_sha256"].items()}}
    file = paths.artifacts / "rgold_warm-RGOLD_summary.json"
    assert warm_gate(ROOT, manifest, paths, c.config)["run_id"] == "warm-RGOLD"
    plan = load_exp_plan(ROOT / "configs/exp_plan_1126.example.yaml").model_dump(mode="json")
    plan.update(split="dev", reps=1)
    plan["concurrency"]["sessions"] = 2
    manifest["plan"] = plan
    # A fabricated local receipt tests the gate's identity comparison; this
    # fixture is not claimed to certify this checkout's isolation suite.
    proof = paths.artifacts / "fabricated_isolation.json"
    receipt = {"passed": True, "command": ["-m", "pytest", "tests/integration/test_isolation.py", "-q"],
               "identity": isolation_identity(ROOT)}
    proof.write_bytes(json_bytes(receipt))
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True}))
    async with httpx.AsyncClient(transport=transport) as client:
        result = await gates(ROOT, manifest, paths, c.config, isolation_evidence=proof, health_client=client)
        assert result["concurrency"] == 2 and result["warm_cache"]
        receipt["identity"]["test_sha256"] = "0" * 64
        proof.write_bytes(json_bytes(receipt))
        with pytest.raises(ValueError, match="isolation receipt"):
            await gates(ROOT, manifest, paths, c.config, isolation_evidence=proof, health_client=client)
    changed = copy.deepcopy(summary)
    changed["identity"]["split"] = "test"
    file.write_bytes(json_bytes(changed))
    with pytest.raises(ValueError, match="warm cache"):
        warm_gate(ROOT, manifest, paths, c.config)
    file.write_bytes(json_bytes(summary))
    image = paths.data_public / "images/post_opt.tif"
    image.write_bytes(b"changed fabricated image")
    with pytest.raises(ValueError, match="warm cache"):
        warm_gate(ROOT, manifest, paths, c.config)
