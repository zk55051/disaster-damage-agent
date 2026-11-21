"""Cross-platform relative path restrictions include Windows stream syntax."""

import pytest


@pytest.mark.parametrize("value", ["synthetic/pre.tif", "images/synthetic/pre.tif",
                                   "checkpoints/synthetic/pre.tif", "images\\synthetic\\pre.tif"])
def test_inventory_resolves_all_inputs_beneath_images(mini_data, event_overrides, value, monkeypatch):
    import json
    import shutil

    from ddagent.data.inventory import build_inventory
    from ddagent.data.io import contained_path, image_relative, safe_relative
    from ddagent.data.public_manifest import make_public_task
    from ddagent.raster.inspect import inspect_raster

    source = mini_data / "tasks/t1_perception_and_assessment.json"
    sample = json.loads(source.read_text(encoding="utf-8"))[0]
    expected = mini_data / "images" / safe_relative(value)
    if value != "synthetic/pre.tif":
        expected.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(mini_data / "images/synthetic/different.tif", expected)
    sample["input_data"]["pre_image"]["image_path"] = value
    source.write_text(json.dumps([sample]), encoding="utf-8")
    assert contained_path(mini_data, image_relative(value)) == expected.resolve()
    opened = []

    def record(path):
        opened.append(path)
        return inspect_raster(path)

    monkeypatch.setattr("ddagent.data.inventory.inspect_raster", record)
    rows, _ = build_inventory(mini_data, event_overrides)
    assert rows
    assert expected.resolve() in opened
    assert inspect_raster(expected)["width"] == (64 if value == "synthetic/pre.tif" else 32)
    public = make_public_task(sample, 0, "dev", "a" * 64, event_overrides)
    assert public.input_handles["@in.pre_image.image_path"].rel_path == value


@pytest.mark.parametrize("value", ["/absolute.tif", "C:\\a.tif", "../a.tif", "a/../../b.tif", "a.tif:ads", "", "."])
def test_image_path_rejects_unsafe_values(value):
    from ddagent.data.io import image_relative

    with pytest.raises(ValueError, match="relative"):
        image_relative(value)


def test_image_resolution_never_falls_back_to_other_roots(mini_data):
    from ddagent.data.io import contained_path, image_relative
    from ddagent.raster.inspect import inspect_raster

    with pytest.raises(FileNotFoundError):
        contained_path(mini_data, image_relative("images/synthetic/pre.tif"))
    with pytest.raises((OSError, ValueError)):
        inspect_raster(contained_path(mini_data, image_relative("synthetic")))


@pytest.mark.parametrize("value", ["folder/image.tif:secret.png", "foo:stream.tif"])
def test_windows_alternate_stream_paths_rejected(value):
    from ddagent.data.io import safe_relative

    with pytest.raises(ValueError, match="relative"):
        safe_relative(value)
