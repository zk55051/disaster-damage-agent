"""Source-bound event exceptions use only fabricated fixture records."""

import copy
import csv
import io
import json
from pathlib import Path

import pytest
import yaml

from ddagent.data.event_deviation import event_map_hash, load_event_deviation
from ddagent.data.events import event_id_from_sample
from ddagent.data.gold import iter_gold_samples, source_task_hashes
from ddagent.data.inventory import build_inventory, draft_whitelist
from ddagent.data.io import json_bytes
from ddagent.data.split import split_inventory
from ddagent.hashing import sha256_file_uncached
from tests.unit.test_data_cli import run


def case(root):
    paths = yaml.safe_load((root / "configs/paths.yaml").read_text(encoding="utf-8"))
    data = Path(paths["data_full"])
    mapping = {sample["sample_id"]: event_id_from_sample(sample["sample_id"], {"synthetic_irregular": "synthetic_delta"})
               for _, sample in iter_gold_samples(data)}
    source = data / "tasks/t1_perception_and_assessment.json"
    samples = json.loads(source.read_text(encoding="utf-8"))
    unknown = copy.deepcopy(samples[0])
    unknown["sample_id"] = "synthetic_unresolved"
    unknown["input_data"]["pre_image"]["image_path"] = "missing_unresolved.tif"
    unknown["tasks"] = [copy.deepcopy(samples[0]["tasks"][1])]
    samples.append(unknown)
    source.write_bytes(json_bytes(samples))
    (root / "configs/event_map.overrides.json").write_bytes(json_bytes(mapping))
    document = {"version": 1, "decision_ref": "docs/OPEN_QUESTIONS.md#synthetic-approval",
                "approved_by": "synthetic user", "reason": "Synthetic count deviation; no invented events",
                "source_tasks_sha256": source_task_hashes(data), "event_map_sha256": event_map_hash(mapping),
                "expected_event_count": 45, "observed_mapped_event_count": 4,
                "qualifying_event_count": 4, "unresolved_sample_ids": ["synthetic_unresolved"]}
    approval = root / "approval.json"
    approval.write_bytes(json_bytes(document))
    return data, mapping, document, approval


def test_explicit_approval_retains_false_and_unresolved_rows(synthetic_project):
    data, mapping, document, _ = case(synthetic_project)
    with pytest.raises(ValueError, match="override"):
        build_inventory(data, mapping)
    rows, summary = build_inventory(data, mapping, event_count_deviation=document)
    assert summary["event_count_matches_45"] is False
    assert summary["all_event_count"] == 4
    assert summary["event_count_deviation"]["unresolved_qualifying_questions"] == 0
    unresolved = [r for r in rows if r["sample_id"] == "synthetic_unresolved"]
    assert len(unresolved) == 1 and unresolved[0]["event_id"] is None and not unresolved[0]["qualifying"]
    assert unresolved[0]["pre_format"] is None and unresolved[0]["pre_has_crs"] is None
    assert unresolved[0]["pre_modality"] == "optical"
    split = split_inventory(rows, summary["source_tasks_sha256"], event_count_deviation=summary["event_count_deviation"])
    baseline = split_inventory([r for r in rows if r["sample_id"] != "synthetic_unresolved"], summary["source_tasks_sha256"])
    assert {k: v for k, v in split.items() if k not in {"generated_at", "event_count_deviation"}} == {
        k: v for k, v in baseline.items() if k != "generated_at"}
    assert not any("unresolved" in s for s in split["dev_task_ids"] + split["test_task_ids_all"])


@pytest.mark.parametrize("field,value", [
    ("version", True), ("expected_event_count", 44), ("approved_by", " "), ("decision_ref", None),
    ("reason", ""), ("event_map_sha256", "0" * 64), ("source_tasks_sha256", {"x": "0" * 64}),
    ("observed_mapped_event_count", 5), ("qualifying_event_count", 3),
    ("unresolved_sample_ids", []), ("unresolved_sample_ids", ["extra"]),
    ("unresolved_sample_ids", ["synthetic_unresolved", "synthetic_unresolved"]), ("unknown", True),
])
def test_invalid_or_stale_approval_fails(synthetic_project, field, value):
    data, mapping, document, _ = case(synthetic_project)
    document[field] = value
    with pytest.raises(ValueError):
        build_inventory(data, mapping, event_count_deviation=document)


def test_unresolved_sample_with_later_qualifying_task_fails(synthetic_project):
    data, mapping, document, _ = case(synthetic_project)
    p = data / "tasks/t1_perception_and_assessment.json"
    samples = json.loads(p.read_text(encoding="utf-8"))
    samples[-1]["tasks"].append(copy.deepcopy(samples[0]["tasks"][0]))
    p.write_bytes(json_bytes(samples))
    document["source_tasks_sha256"] = source_task_hashes(data)
    with pytest.raises(ValueError, match="qualifying"):
        build_inventory(data, mapping, event_count_deviation=document)


@pytest.mark.parametrize("payload", ['{"version":NaN}', '{"version":1,"version":1}'])
def test_nonfinite_or_duplicate_json_rejected(tmp_path, payload):
    p = tmp_path / "bad.json"
    p.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError, match="JSON"):
        load_event_deviation(p)


def test_qualifying_unmapped_not_allowed_even_if_id_looks_derivable(synthetic_project):
    data, mapping, document, _ = case(synthetic_project)
    del mapping["synthetic_alpha_01"]
    document["event_map_sha256"] = event_map_hash(mapping)
    document["unresolved_sample_ids"].append("synthetic_alpha_01")
    with pytest.raises(ValueError, match="qualifying"):
        build_inventory(data, mapping, event_count_deviation=document)


@pytest.mark.parametrize("missing", [None, "", " "])
def test_pure_split_rejects_missing_eligible_event(missing):
    with pytest.raises(ValueError, match="event_id"):
        split_inventory([{"question_id": "synthetic_01_task0", "qualifying": True, "event_id": missing}], {})


def test_cli_requires_same_record_and_rebuilds_after_tampering(synthetic_project):
    root = synthetic_project
    _, _, _, approval = case(root)
    result = run(root, "data", "inventory", "--event-count-deviation", str(approval))
    assert result.returncode == 0, result.stderr
    assert run(root, "data", "split").returncode == 1
    other = root / "other.json"
    doc = json.loads(approval.read_text(encoding="utf-8"))
    doc["reason"] += " changed"
    other.write_bytes(json_bytes(doc))
    assert run(root, "data", "split", "--event-count-deviation", str(other)).returncode == 1
    result = run(root, "data", "split", "--event-count-deviation", str(approval))
    assert result.returncode == 0, result.stderr
    summary_path = root / "artifacts/inventory/summary.json"
    before = summary_path.read_bytes()
    summary = json.loads(before)
    del summary["event_count_deviation"]
    summary["event_count_matches_45"] = True
    summary_path.write_bytes(json_bytes(summary))
    assert run(root, "data", "split").returncode == 1
    summary_path.write_bytes(before)
    table_path = root / "artifacts/inventory/inventory.csv"
    rows = list(csv.DictReader(io.StringIO(table_path.read_text(encoding="utf-8"))))
    rows[0]["post_modality"] = "synthetic_changed_stratum"
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    table_path.write_text(stream.getvalue(), encoding="utf-8", newline="\n")
    summary = json.loads(before)
    summary["inventory_sha256"] = sha256_file_uncached(table_path)
    summary_path.write_bytes(json_bytes(summary))
    result = run(root, "data", "split", "--event-count-deviation", str(approval))
    assert result.returncode == 1 and "rows differ" in result.stderr


def test_stage1_rebuild_uses_recorded_approval_and_headers(synthetic_project):
    root = synthetic_project
    _, _, _, approval = case(root)
    assert run(root, "data", "inventory", "--event-count-deviation", str(approval),
               "--header-scope", "qualifying").returncode == 0
    assert run(root, "data", "split", "--event-count-deviation", str(approval)).returncode == 0
    split = json.loads((root / "configs/event_split.json").read_text(encoding="utf-8"))
    assert split["header_scope"] == "qualifying" and split["event_count_deviation"]["verified"]
    from ddagent.prereg.freeze import freeze

    record = freeze(root, stage=1)
    assert record["stage1"]["event_count_deviation"] == split["event_count_deviation"]


def test_header_scope_skips_only_nonqualifying_headers(synthetic_project):
    data, mapping, document, _ = case(synthetic_project)
    p = data / "tasks/t1_perception_and_assessment.json"
    samples = json.loads(p.read_text(encoding="utf-8"))
    mapped_nonqual = copy.deepcopy(samples[-1])
    mapped_nonqual["sample_id"] = "synthetic_mapped_nonqual"
    mapping[mapped_nonqual["sample_id"]] = "synthetic_delta"
    samples.append(mapped_nonqual)
    p.write_bytes(json_bytes(samples))
    document.update(source_tasks_sha256=source_task_hashes(data), event_map_sha256=event_map_hash(mapping))
    with pytest.raises(FileNotFoundError):
        build_inventory(data, mapping, event_count_deviation=document)
    rows, summary = build_inventory(data, mapping, event_count_deviation=document, header_scope="qualifying")
    assert summary["header_scope"] == "qualifying"
    assert any(r["sample_id"] == "synthetic_mapped_nonqual" and r["pre_format"] is None for r in rows)
    samples[0]["input_data"]["pre_image"]["image_path"] = "missing_qualifying.tif"
    p.write_bytes(json_bytes(samples))
    document["source_tasks_sha256"] = source_task_hashes(data)
    with pytest.raises(FileNotFoundError):
        build_inventory(data, mapping, event_count_deviation=document, header_scope="qualifying")


def test_explicit_planning_tools_are_complete_and_validated():
    rows = [{"qualifying": True, "tools": "a|b"}, {"qualifying": True, "tools": "a"}]
    draft = draft_whitelist(rows, known_tools={"a", "b", "c"}, max_dora_tools=3, selected_tools=["b", "a", "c"])
    assert draft["tools"] == ["b", "a", "c"] and draft["coverage"] == 1
    assert "explicit" in draft["source"]
    assert not draft_whitelist(rows, known_tools={"a", "b"}, selected_tools=["a"])["coverage_target_met"]
    for selected, limit in (([], 3), (["a", "a"], 3), (["unknown"], 3), (["a", "b"], 1)):
        with pytest.raises(ValueError):
            draft_whitelist(rows, known_tools={"a", "b"}, max_dora_tools=limit, selected_tools=selected)


def test_expanded_planning_requires_independent_output_before_inventory(synthetic_project):
    root = synthetic_project
    _, _, _, approval = case(root)
    old = (root / "configs/tool_whitelist.json").read_bytes()
    selected = root / "tools.json"
    selected.write_bytes(json_bytes({"tools": ["seg.building_damage", "seg.building_damage_opt_sar", "ras.area"]}))
    for options in (("--dora-tool-limit", "49"), ("--planning-tools", str(selected)),
                    ("--dora-tool-limit", "49", "--whitelist-out", "configs/tool_whitelist.json")):
        result = run(root, "data", "inventory", *options)
        assert result.returncode == 1 and "independent" in result.stderr
    result = run(root, "data", "inventory", "--event-count-deviation", str(approval),
                 "--planning-tools", str(selected), "--dora-tool-limit", "49",
                 "--whitelist-out", str(root.parent / "independent_plan.json"))
    assert result.returncode == 0, result.stderr
    assert (root / "configs/tool_whitelist.json").read_bytes() == old


@pytest.mark.parametrize("mutation", ["mapping", "source", "eligibility", "planning_missing", "planning_changed"])
def test_split_revalidates_sources_eligibility_and_planning(synthetic_project, mutation):
    root = synthetic_project
    data, _, _, approval = case(root)
    assert run(root, "data", "inventory", "--event-count-deviation", str(approval)).returncode == 0
    if mutation == "mapping":
        path = root / "configs/event_map.overrides.json"
        mapping = json.loads(path.read_text(encoding="utf-8"))
        mapping["synthetic_alpha_01"] = "synthetic_changed"
        path.write_bytes(json_bytes(mapping))
    elif mutation == "source":
        path = data / "tasks/t1_perception_and_assessment.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    elif mutation == "eligibility":
        path = root / "artifacts/inventory/inventory.csv"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("True", "False", 1), encoding="utf-8", newline="\n")
        summary_path = root / "artifacts/inventory/summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["inventory_sha256"] = sha256_file_uncached(path)
        summary_path.write_bytes(json_bytes(summary))
    else:
        path = root / "configs/tool_whitelist.json"
        if mutation == "planning_missing":
            path.unlink()
        else:
            path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    result = run(root, "data", "split", "--event-count-deviation", str(approval))
    assert result.returncode == 1


@pytest.mark.parametrize("mutation", ["remove_summary", "header_scope", "remove_audit", "planning"])
def test_cli_split_freeze_cannot_drop_inventory_evidence(synthetic_project, mutation):
    root = synthetic_project
    _, _, _, approval = case(root)
    assert run(root, "data", "inventory", "--event-count-deviation", str(approval)).returncode == 0
    assert run(root, "data", "split", "--event-count-deviation", str(approval)).returncode == 0
    summary_path = root / "artifacts/inventory/summary.json"
    if mutation == "remove_summary":
        summary_path.unlink()
    elif mutation == "planning":
        path = root / "configs/tool_whitelist.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    else:
        path = root / "configs/event_split.json"
        split = json.loads(path.read_text(encoding="utf-8"))
        if mutation == "header_scope":
            split["header_scope"] = "qualifying"
        else:
            del split["event_count_deviation"]
        path.write_bytes(json_bytes(split))
    from ddagent.prereg.freeze import freeze

    with pytest.raises((ValueError, OSError)):
        freeze(root, stage=1)
    assert not (root / "configs/preregistration.json").exists()
