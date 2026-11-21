"""UTC timestamp contract checks."""

import re
from datetime import UTC

import pytest

from ddagent.timeutil import parse_iso, utc_now_iso


def test_utc_milliseconds_and_offset_parsing():
    stamp = utc_now_iso()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", stamp)
    assert parse_iso(stamp).tzinfo == UTC
    assert parse_iso("2026-11-21T03:00:00.123+03:00") == parse_iso("2026-11-21T00:00:00.123Z")


def test_naive_timestamp_rejected():
    with pytest.raises(ValueError, match="timezone"):
        parse_iso("2026-11-21T00:00:00")
