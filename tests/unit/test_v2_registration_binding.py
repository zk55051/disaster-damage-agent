"""Expanded snapshots bind actual versioned files without changing v1 shapes."""

import copy

import pytest
import yaml

from ddagent.config import load_gateway
from ddagent.contracts.extract import extract_dora
from ddagent.contracts.merge import load_overrides, merge_contracts
from ddagent.data.io import json_bytes
from ddagent.data.roots import build_public_root
from ddagent.gateway.sessions import NewSession, SessionConflict, SessionStore
from ddagent.prereg.freeze import freeze
from ddagent.prereg.snapshot import project_paths, protocol_snapshot
from ddagent.prereg.verify import verify
from ddagent.schemas.tool_contracts import Whitelist
from tests.helpers.cpu_v2 import OVERRIDES, ROOT, contracts
from tests.unit.test_prereg import commit


def prepare(root):
    schema = extract_dora(ROOT / "third_party/DORA")
    overrides = load_overrides(OVERRIDES)
    whitelist = Whitelist(tools=overrides.initial_whitelist, source="synthetic v2 fixture",
                          approved_by="synthetic reviewer", generated_at="2026-11-23T00:00:00Z")
    bundle = merge_contracts(schema, overrides, whitelist)
    directory = root / "configs/v2"
    directory.mkdir()
    (directory / "tool_contracts.json").write_bytes(json_bytes(bundle.model_dump(mode="json")))
    (directory / "whitelist.json").write_bytes(json_bytes(whitelist.model_dump(mode="json")))
    file = root / "configs/gateway.yaml"
    gateway = yaml.safe_load(file.read_text(encoding="utf-8"))
    gateway.update(contracts=str(directory / "tool_contracts.json"), whitelist=str(directory / "whitelist.json"))
    file.write_text(yaml.safe_dump(gateway), encoding="utf-8")
    return bundle, file


def test_v2_snapshot_uses_selected_files_and_preserves_legacy_defaults(synthetic_project):
    root = synthetic_project
    legacy = (root / "configs/tool_contracts.json").read_bytes()
    prepare(root)
    state = protocol_snapshot(root)
    assert "configs/v2/tool_contracts.json" in state["file_sha256"]
    assert "configs/v2/whitelist.json" in state["file_sha256"]
    assert "configs/tool_contracts.json" not in state["file_sha256"]
    assert (root / "configs/tool_contracts.json").read_bytes() == legacy


def test_initial_v2_example_cannot_be_frozen_as_formal(synthetic_project):
    root = synthetic_project
    _, path = prepare(root)
    config = load_gateway(path)
    config.contracts.write_bytes(json_bytes(contracts().model_dump(mode="json")))
    with pytest.raises(ValueError, match="formal whitelist"):
        protocol_snapshot(root)


@pytest.mark.anyio
async def test_v2_frozen_session_rejects_runtime_contract_substitution(synthetic_project):
    root = synthetic_project
    _, gateway_file = prepare(root)
    first = freeze(root, stage=1)
    commit(root)
    freeze(root, stage=2)
    assert verify(root)["ok"]
    config = load_gateway(gateway_file)
    config.paths_config = root / "configs/paths.yaml"
    paths = project_paths(root)
    build_public_root(paths.data_full, paths.data_public)
    paths.runs_root.mkdir()
    store = SessionStore(config, paths, project_root=root)
    request = NewSession(run_id="v2-frozen", task_id=first["stage1"]["test_task_ids"][0], split="test", group="G2")
    state, _ = await store.create(request)
    assert state.state == "open"
    # The old registration still verifies on disk, but another running bundle
    # must not borrow it simply because profiles and budgets are identical.
    changed = copy.deepcopy(config)
    changed.contracts = root / "alternate.json"
    changed.contracts.write_bytes(json_bytes(contracts().model_dump(mode="json")))
    second = SessionStore(changed, paths, project_root=root)
    request = request.model_copy(update={"run_id": "v2-substituted"})
    with pytest.raises(SessionConflict, match="running contracts"):
        await second.create(request)
    assert not (paths.runs_root / request.run_id).exists()
    assert verify(root)["ok"]


def test_v2_executor_cannot_use_a_different_bundle_from_session_store(gateway_case):
    from ddagent.gateway.executor import Executor

    with pytest.raises(ValueError, match="must match"):
        Executor(gateway_case.config, contracts(), gateway_case.store, gateway_case.bridge)
