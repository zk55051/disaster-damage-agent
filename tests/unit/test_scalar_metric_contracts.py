"""Offline metrics select the same reviewed contract identity as runtime."""

from types import SimpleNamespace

import pytest

from ddagent.data.io import json_bytes
from ddagent.eval.strict import metric_contracts
from tests.helpers.cpu_v2 import ROOT, contracts
from tests.helpers.scalar_flow import OVERRIDES


def test_versioned_metrics_require_matching_closed_run_receipt(tmp_path):
    expanded = contracts(OVERRIDES)
    path = tmp_path / "contracts.json"
    path.write_bytes(json_bytes(expanded.model_dump(mode="json")))
    run = SimpleNamespace(replay={"env": {"contracts_sha256": expanded.contracts_sha256}})
    context = SimpleNamespace(sessions={"synthetic": run, "missing": None})
    assert metric_contracts(ROOT, context, path) == expanded
    with pytest.raises(ValueError, match="contracts differ"):
        metric_contracts(ROOT, context)
    run.replay = {}
    with pytest.raises(ValueError, match="contracts differ"):
        metric_contracts(ROOT, context, path)


def test_legacy_default_metrics_preserve_unclosed_fixture_support():
    context = SimpleNamespace(sessions={"synthetic": SimpleNamespace(replay={})})
    assert metric_contracts(ROOT, context).version == 1
