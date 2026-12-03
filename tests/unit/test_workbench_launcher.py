import json
import runpy
from pathlib import Path

import pytest

from ddagent.config import load_gateway, load_paths
from ddagent.gateway.schema_profiles import WORKFLOW_TOOLS
from ddagent.product import workbench_launch as launch

ROOT = Path(__file__).resolve().parents[2]


def test_private_config_and_in_memory_credentials(tmp_path, monkeypatch):
    resources = tmp_path / "seed"
    resources.mkdir()
    (resources / ".ddagent_public_root.json").write_text("{}", encoding="utf8")
    contracts = ROOT / "configs/tool_contracts.json"
    monkeypatch.setenv("DDA_WORKBENCH_RESOURCES", str(resources))
    monkeypatch.setenv("DDA_WORKBENCH_CONTRACTS", str(contracts))
    monkeypatch.setenv("OTHER_API_KEY", "test-no-forward")
    runtime = tmp_path / "local"
    env = launch.gateway_environment(runtime, "test-secret-value")
    assert "OTHER_API_KEY" not in env
    assert env["DDA_MAAS_API_KEY"] == "test-secret-value"
    assert Path(env["TEMP"]).is_relative_to(runtime)
    ticket = env["DDA_WORKBENCH_TICKET"]
    assert len(ticket) >= 40 and launch.gateway_environment(runtime, "")["DDA_WORKBENCH_TICKET"] != ticket
    assert "DDA_MAAS_API_KEY" not in launch.gateway_environment(runtime, "")
    cfg = load_gateway(launch.make_config(ROOT, runtime, tmp_path / "registry", 55101))
    assert set(cfg.mcp.expose_tools) == WORKFLOW_TOOLS
    assert (cfg.server.host, cfg.server.port) == ("127.0.0.1", 55101)
    paths = load_paths(cfg.paths_config)
    for path in [cfg.logging.dir, cfg.product.runtime_root, paths.cache_root, paths.runs_root, paths.bridge_tmp]:
        assert path.is_relative_to(runtime)
    text = "".join(p.read_text("utf8") for p in (runtime / "config").iterdir())
    assert all(env[k] not in text for k in ("DDA_MAAS_API_KEY", "DDA_WORKBENCH_TICKET", "DDA_ADMIN_TOKEN"))


def test_owner_controls_scoped_to_instance_and_synced_paths_rejected(tmp_path):
    launcher = runpy.run_path(str(ROOT / "scripts/run_workbench.py"))
    with pytest.raises(ValueError, match="OneDrive"):
        launcher["safe_root"](tmp_path / "OneDrive - demo" / "runtime")
    owner_id = "a" * 32
    launcher["save"](tmp_path / "owner.json", {"owner_id": owner_id, "phase": "ready"})
    launcher["request"](tmp_path, "pair", "a1" * 8)
    assert json.loads((tmp_path / f"{owner_id}-pair.json").read_bytes()) == {"pair": "a1" * 8}
    with pytest.raises(ValueError, match="公开配对号"):
        launcher["request"](tmp_path, "pair", "not a pair")
