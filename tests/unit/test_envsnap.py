"""Snapshot collection uses installed metadata and pinned bytes, never torch import."""

import sys

import pytest

from ddagent.envsnap import EnvironmentCollector


def test_snapshot_is_cached_and_optional_cuda_metadata_can_be_missing(gateway_case, monkeypatch):
    from ddagent import envsnap
    c = gateway_case
    imported = "torch" in sys.modules
    command = envsnap._command
    def collect(args, root):
        return None if args[0] == "nvidia-smi" else command(args, root)
    monkeypatch.setattr(envsnap, "_command", collect)
    collector = EnvironmentCollector(c.store, c.contracts)
    first = collector.get()
    assert first.driver is None and first.gpu_name is None
    assert first.dora_commit == c.contracts.dora_commit and first.dora_inference_patch == "none"
    assert ("torch" in sys.modules) == imported
    def unavailable(*args):
        raise AssertionError("cached snapshot should not recollect")
    monkeypatch.setattr(envsnap, "_command", unavailable)
    assert collector.get() == first and collector.get() is not first


def test_required_provenance_does_not_fabricate_hash(gateway_case, monkeypatch):
    from ddagent import envsnap
    monkeypatch.setattr(envsnap, "_command", lambda *a: None)
    with pytest.raises(ValueError, match="required environment provenance"):
        EnvironmentCollector(gateway_case.store, gateway_case.contracts).get()
