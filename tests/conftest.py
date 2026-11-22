"""Shared synthetic test setup; no real data or network."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml


@pytest.fixture
def directory_alias():
    """Create a junction on Windows 3.11, a directory symlink elsewhere."""
    def create(link, target):
        if os.name == "nt":
            shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command",
                            "New-Item -ItemType Junction -Path $env:DDA_TEST_LINK -Target $env:DDA_TEST_TARGET -ErrorAction Stop | Out-Null"],
                           env={**os.environ, "DDA_TEST_LINK": str(link), "DDA_TEST_TARGET": str(target)},
                           capture_output=True, check=True, timeout=15)
        else:
            link.symlink_to(target, target_is_directory=True)
    return create


@pytest.fixture
def anyio_backend():
    """Bridge transports use asyncio on both Windows and Linux."""
    return "asyncio"


@pytest.fixture
def gateway_case(tmp_path):
    """Only resource fixtures and hand-authored PublicTasks; never gold imports."""
    import importlib.util
    from types import SimpleNamespace

    from ddagent.config import load_gateway, load_paths
    from ddagent.contracts.loader import load_contracts
    from ddagent.dora_bridge.fake_bridge import FakeBridge
    from ddagent.gateway.executor import Executor
    from ddagent.gateway.sessions import SessionStore

    helper_path = Path(__file__).parent / "helpers/gateway_synthetic.py"
    spec = importlib.util.spec_from_file_location("gateway_case_helper", helper_path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    config = load_gateway(helper.setup(tmp_path / "gateway", 0))
    paths = load_paths(config.paths_config)
    contracts = load_contracts(config.contracts)
    paths.runs_root.mkdir()
    store = SessionStore(config, paths)
    bridge = FakeBridge(paths.bridge_tmp)
    return SimpleNamespace(config=config, paths=paths, contracts=contracts, store=store, bridge=bridge,
                           executor=Executor(config, contracts, store, bridge))


@pytest.fixture
def pre_case():
    """In-memory synthetic receipts for pure rule tests; no disk or tool side effects."""
    from types import SimpleNamespace

    from ddagent.contracts.loader import load_contracts
    from ddagent.guards.pre import PreContext, resolve_records
    from ddagent.ledger.handles import HandleRegistry
    from ddagent.raster.inspect import inspect_raster, inspect_vector
    from ddagent.schemas.ledger import Artifact, ArtifactInput, Producer
    from ddagent.schemas.session import InputRecord, Session

    repo = Path(__file__).resolve().parents[1]
    examples = json.loads((repo / "tests/fixtures/contracts.json").read_text(encoding="utf-8"))
    contracts = load_contracts(repo / "configs/tool_contracts.json")
    state = Session.model_validate(examples["Session"])
    pre = InputRecord.model_validate(examples["InputRecord"])
    pre.declared.timestamp = "2026-01-01T00:00:00Z"
    post = pre.model_copy(deep=True, update={"handle": "@in.post_image.image_path", "role": "post_image",
                                          "abs_path": "/synthetic/post.tif"})
    post.declared.timestamp = "2026-02-01T00:00:00Z"
    osm = pre.model_copy(deep=True, update={"handle": "@in.osm.path", "role": "vector_layer",
                                         "abs_path": "/synthetic/osm.geojson", "frame": "world:EPSG:4326"})
    osm.file = inspect_vector(repo / "tests/fixtures/osm_hospitals.geojson")
    mask = Artifact.model_validate(examples["Artifact"])
    mask.key = f"{state.run_id}/{state.task_id}/a1/{mask.handle}"
    vector = mask.model_copy(deep=True, update={"handle": "@s1.vector_path", "call_id": "c-0001",
        "output_key": "vector_path", "kind": "vector", "path": "/synthetic/vector.geojson",
        "producer": Producer(tool="ras.vectorize", step_idx=1, category="stat"),
        "inputs": [ArtifactInput(param="mask_path", handle=mask.handle, sha256=mask.sha256)]})
    vector.key = f"{state.run_id}/{state.task_id}/a1/{vector.handle}"
    registry = HandleRegistry([pre, post, osm], {mask.handle: mask, vector.handle: vector})

    def context(name, args):
        tool = contracts.tools.get(name)
        return PreContext(tool, args, resolve_records(args, tool, registry), registry, contracts, state,
                          frozenset({"c-0000", "c-0001"}))

    return SimpleNamespace(context=context, pre=pre, post=post, osm=osm, mask=mask, vector=vector,
        registry=registry, contracts=contracts, state=state,
        small_header=inspect_raster(repo / "tests/fixtures/rasters/post_opt_48.tif"))


@pytest.fixture
def mini_data(tmp_path):
    target = tmp_path / "data_full"
    shutil.copytree(Path(__file__).parent / "fixtures/mini_dora", target)
    return target


@pytest.fixture
def event_overrides(mini_data):
    return json.loads((mini_data / "event_map.overrides.json").read_text(encoding="utf-8"))


@pytest.fixture
def synthetic_project(tmp_path, mini_data, event_overrides):
    """Freeze only inside a new Git repository containing fabricated tasks."""
    from ddagent.data.inventory import build_inventory
    from ddagent.data.io import json_bytes
    from ddagent.data.split import split_inventory

    repo = Path(__file__).resolve().parents[1]
    project = tmp_path / "project"
    for directory in ("configs", "docs", "prompts/runtime", "src"):
        (project / directory).mkdir(parents=True)
    for name in ("gateway", "llm"):
        shutil.copyfile(repo / f"configs/{name}.example.yaml", project / f"configs/{name}.yaml")
    # Actual protocol shapes, but only a synthetic credential-bearing URL.
    llm = yaml.safe_load((project / "configs/llm.yaml").read_text(encoding="utf-8"))
    llm["base_url"] = "https://user:synthetic-secret@example.invalid/v1?token=hidden"
    (project / "configs/llm.yaml").write_text(yaml.safe_dump(llm), encoding="utf-8")
    for name in ("04_eval_spec.md", "05_experiments.md"):
        (project / "docs" / name).write_text("Synthetic audit document\n", encoding="utf-8")
    (project / "src/synthetic.py").write_text("SYNTHETIC = True\n", encoding="utf-8")
    (project / "prompts/runtime/synthetic.md").write_text("Synthetic runtime\n", encoding="utf-8")
    for name in ("tool_contracts.json", "tool_whitelist.json"):
        (project / "configs" / name).write_bytes(json_bytes({"synthetic": True}))
    shutil.copyfile(repo / "configs/dora_tools_schema.json", project / "configs/dora_tools_schema.json")
    (project / "configs/exp_plan_1126.yaml").write_text("exp_id: synthetic\n", encoding="utf-8")
    paths = {key: str(tmp_path / key) for key in ("gold_root", "runs_root", "cache_root", "bridge_tmp", "eval_root")}
    paths.update(data_full=str(mini_data), data_public=str(tmp_path / "public"),
                 public_tasks=str(tmp_path / "public_tasks"), artifacts="artifacts",
                 event_split="configs/event_split.json", preregistration="configs/preregistration.json")
    (project / "configs/paths.yaml").write_text(yaml.safe_dump(paths), encoding="utf-8")
    (project / "configs/event_map.overrides.json").write_bytes(json_bytes(event_overrides))
    rows, summary = build_inventory(mini_data, event_overrides)
    (project / "configs/event_split.json").write_bytes(json_bytes(split_inventory(rows, summary["source_tasks_sha256"])))
    (project / ".gitignore").write_text("configs/paths.yaml\nconfigs/gateway.yaml\nconfigs/llm.yaml\n", encoding="utf-8")
    subprocess.run(["git", "init", str(project)], capture_output=True, check=True)
    git_commit(project)
    return project


def git_commit(project):
    subprocess.run(["git", "-C", str(project), "add", "."], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(project), "-c", "user.name=Synthetic", "-c",
                    "user.email=synthetic@example.invalid", "commit", "-m", "synthetic fixture"],
                   capture_output=True, check=True)
