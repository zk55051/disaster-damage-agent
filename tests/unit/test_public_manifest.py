"""Public metadata normalization and recursive leakage rejection."""

import copy
import json

import pytest


def test_nested_handles_roles_classes_and_answer_fields(mini_data, event_overrides):
    from ddagent.data.gold import load_gold_samples
    from ddagent.data.public_manifest import make_public_task

    sample = load_gold_samples(mini_data, "t1")[0]
    sample["input_data"]["temporal_images"] = [{"path": "synthetic/post.png"}]
    sample["extra"] = {"nested": ["synthetic/zero.tif"]}
    before = copy.deepcopy(sample)
    public = make_public_task(sample, 0, "dev", "a" * 64, event_overrides)
    data = public.model_dump(mode="json")
    assert data["metadata"]["input_data"]["osm"]["layers"][0]["path"] == "@in.osm.layers.0.path"
    assert data["input_handles"]["@in.osm.layers.0.path"] == {
        "schema_version": "1.0", "keypath": ["osm", "layers", 0, "path"],
        "rel_path": "synthetic/osm.geojson", "role": "vector_layer"}
    assert data["input_handles"]["@in.temporal_images.0.path"]["role"] == "temporal_image"
    assert data["input_handles"]["@in.pre_image.image_path"]["role"] == "pre_image"
    assert data["metadata"]["extra"]["nested"][0] == "@in.extra.nested.0"
    assert data["answer_fields"] == {"area": "scalar_continuous"}
    assert data["metadata"]["classes"]["roads"]["3"] == "blocked"
    assert sample == before
    assert "final_answer" not in json.dumps(data)


@pytest.mark.parametrize("key", ["tasks", "trajectory", "tools", "final_answer", "eval_spec", "expected_trajectory"])
def test_forbidden_keys_rejected_recursively(mini_data, event_overrides, key):
    from ddagent.data.gold import load_gold_samples
    from ddagent.data.public_manifest import make_public_task

    sample = load_gold_samples(mini_data, "t1")[0]
    sample["extra"] = [{"deep": {key: "synthetic forbidden"}}]
    with pytest.raises(ValueError, match="forbidden"):
        make_public_task(sample, 0, "dev", "a" * 64, event_overrides)


def test_direct_test_generation_and_unsafe_paths_rejected(mini_data, event_overrides, tmp_path):
    from ddagent.data.gold import load_gold_samples
    from ddagent.data.public_manifest import make_public_task, prepare_manifests

    with pytest.raises(ValueError, match="stage 1"):
        prepare_manifests(mini_data, tmp_path, "test", [], event_overrides)
    sample = load_gold_samples(mini_data, "t1")[0]
    sample["input_data"]["pre_image"]["image_path"] = "../tasks/secret.json"
    with pytest.raises(ValueError, match="relative"):
        make_public_task(sample, 0, "dev", "a" * 64, event_overrides)


def test_input_ref_preserves_dataset_relative_path_spelling(mini_data, event_overrides):
    """04 §3.1 requires rel_path to retain the gold input_data spelling."""
    from ddagent.data.gold import load_gold_samples
    from ddagent.data.public_manifest import make_public_task

    sample = load_gold_samples(mini_data, "t1")[0]
    public = make_public_task(sample, 0, "dev", "a" * 64, event_overrides)
    assert public.input_handles["@in.pre_image.image_path"].rel_path == sample["input_data"]["pre_image"]["image_path"]
