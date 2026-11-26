"""Untrusted names cannot become download paths or injected HTTP headers."""

import re

import pytest

from ddagent.gateway.evidence import download_filename


@pytest.mark.parametrize("task,key,suffix", [
    ("../../bad\\name_task0", "@s1../mask\r\nInjected: value", ".PNG"),
    ("灾害\x00\x1f\x7f_task0", 'path/\\.."@', ".geojson"),
    ("x" * 1000, "y" * 1000, ".tiff"),
    ("...", "@", ".evil"),
    ("task", "mask", '.png\r\nInjected: value'),
    ("task", "mask", ""),
])
def test_download_names_are_safe_and_bounded(task, key, suffix):
    name = download_filename(task, key, suffix, 42)
    assert re.fullmatch(r"[A-Za-z0-9_-]+_s42_[A-Za-z0-9_-]+\.[a-z]+", name)
    assert all(value not in name for value in ("@", "..", "/", "\\", "\r", "\n", "\x00", "\x7f"))
    assert len(name) <= 220
    assert name.endswith(suffix.lower() if suffix in {".PNG", ".geojson", ".tiff"} else ".bin")


def test_download_name_rejects_unbounded_producer_metadata():
    with pytest.raises(ValueError, match="safe length"):
        download_filename("task", "mask", ".png", 10 ** 300)
