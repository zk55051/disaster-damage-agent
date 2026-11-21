"""Cross-platform relative path restrictions include Windows stream syntax."""

import pytest


@pytest.mark.parametrize("value", ["folder/image.tif:secret.png", "foo:stream.tif"])
def test_windows_alternate_stream_paths_rejected(value):
    from ddagent.data.io import safe_relative

    with pytest.raises(ValueError, match="relative"):
        safe_relative(value)
