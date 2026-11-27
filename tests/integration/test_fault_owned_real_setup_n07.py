"""Native bridge construction is offline and validates the actual owned root."""

from pathlib import Path

import pytest

from ddagent.data.roots import MARKER, verify_public_root
from ddagent.dora_bridge.stdio_bridge import StdioBridge
from ddagent.faults.resources import snapshot
from ddagent.faults.run_faults import fixture_inputs, prepare_runtime

ROOT = Path(__file__).resolve().parents[2]


def test_native_bridge_is_constructed_only_after_owned_copies_have_valid_marker(tmp_path):
    tasks, source = fixture_inputs(ROOT, tmp_path)
    before = {str(path): snapshot(path) for path in (source / "images").iterdir()}
    runtime = prepare_runtime(ROOT, tmp_path / "owned", tasks[:1], source, bridge="real")
    assert isinstance(runtime.bridge.inner, StdioBridge)
    assert not runtime.bridge.inner._started and not runtime.bridge.inner._services
    assert verify_public_root(runtime.paths.data_public)
    marker = runtime.paths.data_public / MARKER
    assert marker in runtime.owned.paths
    copies = [path for path in runtime.owned.paths if path.parent.name == "images"]
    assert copies and all(path.stat().st_nlink == 1 for path in copies)
    assert {str(path): snapshot(path) for path in (source / "images").iterdir()} == before
    copies[0].write_bytes(b"tampered synthetic independent copy")
    with pytest.raises(ValueError, match="manifest mismatch"):
        verify_public_root(runtime.paths.data_public)
    assert {str(path): snapshot(path) for path in (source / "images").iterdir()} == before
