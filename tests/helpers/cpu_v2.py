"""Source-reviewed contracts and generated arithmetic fixtures, no real data."""

import json
from pathlib import Path

from ddagent.contracts.extract import extract_dora
from ddagent.contracts.merge import load_overrides, merge_contracts
from ddagent.data.io import json_bytes
from ddagent.gateway.executor import Executor
from ddagent.gateway.sessions import SessionStore

ROOT = Path(__file__).resolve().parents[2]
OVERRIDES = ROOT / "configs/tool_contracts.cpu_v2.overrides.example.yaml"
SCALAR_TOOLS = {"calc.add", "calc.mul", "calc.sub", "calc.diff", "calc.greater_than",
                "calc.volume", "logi.truck_trips"}


def contracts(overrides_path=OVERRIDES):
    return merge_contracts(extract_dora(ROOT / "third_party/DORA"), load_overrides(overrides_path))


def cases():
    return json.loads((ROOT / "tests/fixtures/cpu_scalar_cases.json").read_text(encoding="utf-8"))


def configure(case, overrides_path=OVERRIDES):
    case.contracts = contracts(overrides_path)
    path = case.config.paths_config.parent / "cpu_v2_contracts.json"
    path.write_bytes(json_bytes(case.contracts.model_dump(mode="json")))
    case.config.contracts = path
    case.store = SessionStore(case.config, case.paths)
    case.executor = Executor(case.config, case.contracts, case.store, case.bridge)
    return case
