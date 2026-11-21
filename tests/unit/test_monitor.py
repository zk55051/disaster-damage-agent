import os
import sys
import time

from ddagent.gateway.monitor import ResourceSampler


def test_missing_nvml_real_psutil_and_short_call(monkeypatch):
    monkeypatch.setitem(sys.modules, "pynvml", None)
    with ResourceSampler(0, os.getpid()) as sampler:
        pass
    assert sampler.peak_vram_mb is sampler.vram_baseline_mb is None
    assert sampler.peak_rss_mb > 0 and len(sampler.samples) >= 2
    assert not sampler._thread.is_alive() and sampler.errors


def test_missing_psutil_and_process_exit(monkeypatch):
    monkeypatch.setitem(sys.modules, "psutil", None)
    with ResourceSampler(0, os.getpid()) as sampler:
        pass
    assert sampler.peak_rss_mb is None
    monkeypatch.undo()
    with ResourceSampler(0, None) as sampler:
        pass
    assert sampler.peak_rss_mb is None and "PID unavailable" in " ".join(sampler.errors)


def test_controlled_baseline_peak_samples_and_failures(monkeypatch):
    values = iter([10, 40, 20, 30, 30, 30, 30, 30])
    monkeypatch.setattr(ResourceSampler, "_initialize", lambda self: None)
    monkeypatch.setattr(ResourceSampler, "_read_vram", lambda self: next(values, 30))
    monkeypatch.setattr(ResourceSampler, "_read_rss", lambda self: 80)
    with ResourceSampler(0, 123, interval_s=.01) as sampler:
        time.sleep(.035)
    assert sampler.vram_baseline_mb == 10 and sampler.peak_vram_mb == 40
    assert sampler.peak_rss_mb == 80 and len(sampler.samples) >= 4
    assert max(s["vram_mb"] for s in sampler.samples) == sampler.peak_vram_mb
    with ResourceSampler(0, 123) as sampler:
        monkeypatch.setattr(sampler, "_read_rss", lambda: (_ for _ in ()).throw(ProcessLookupError("gone")))
        monkeypatch.setattr(sampler, "_read_vram", lambda: (_ for _ in ()).throw(RuntimeError("lost")))
    assert sampler.peak_rss_mb is sampler.peak_vram_mb is sampler.vram_baseline_mb is None
    assert len(sampler.errors) == 2
