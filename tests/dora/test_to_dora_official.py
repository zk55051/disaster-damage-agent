"""Unmodified pinned evaluator reads newly converted synthetic runs."""

import json

import pytest

from ddagent.data.dora_compat import TASKS
from ddagent.eval.gold_filter import filter_gold
from ddagent.eval.official import TRAJECTORY_METRICS, make_record, parse_official, run_official
from ddagent.eval.steps import dora_steps
from ddagent.eval.to_dora import trajectory

pytestmark = pytest.mark.dora


def test_converted_gold_perfect_with_real_evaluate(mini_data, tmp_path):
    from ddagent.pipelines.rgold import steps_of

    # This fresh copy uses the pinned evaluator's documented representation:
    # a wrapper followed by expanded siblings (not the nested-only fixture).
    for file in (mini_data / "tasks").glob("*.json"):
        samples = json.loads(file.read_text(encoding="utf-8"))
        for sample in samples:
            for task in sample["tasks"]:
                if any(node.get("call") == "tool.loop" for node in task["trajectory"]):
                    flattened = steps_of(task["trajectory"])
                    task["trajectory"] = [{"call": "tool.loop", "args": {"loop_over": []}},
                        *[{"call": s.tool, "args": s.args, "obs": s.obs} for s in flattened]]
        file.write_text(json.dumps(samples), encoding="utf-8")
    ids = ["synthetic_alpha_01_task1", "synthetic_alpha_02_task0", "synthetic_gamma_01_task0"]
    filtered = filter_gold(mini_data / "tasks", ids, tmp_path / "filtered")
    for variant in ("raw", "resolved"):
        run = tmp_path / variant
        for stem in TASKS.values():
            file = filtered / (stem + ".json")
            if not file.exists():
                continue
            records = []
            for sample in json.loads(file.read_text(encoding="utf-8")):
                for index, task in enumerate(sample["tasks"]):
                    qid = f"{sample['sample_id']}_task{index}"
                    if qid not in ids:
                        continue
                    converted = trajectory(dora_steps(task), {}, variant)
                    meta = {**task, "sample_id": sample["sample_id"], "question_id": qid}
                    records.append(make_record(meta, task["final_answer"], converted, None, 0))
            if records:
                (run / stem).mkdir(parents=True)
                (run / stem / "benchmark.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
        output = tmp_path / f"official_{variant}.json"
        run_official(run, filtered, output)
        for score in parse_official(output, ids).values():
            assert score.task_score == 1 and all(v == 1 for v in score.field_scores.values())
            assert all(getattr(score, key) == 1 for key in TRAJECTORY_METRICS)


def test_np001_strict_official_contrast_unchanged_tolerances():
    from dora import evaluation as ev

    from ddagent.eval.np001 import cases
    from ddagent.eval.steps import Step
    from ddagent.eval.strict import parameter_metrics
    from ddagent.pipelines.rgold import steps_of

    for case in cases():
        official = ev.metric_parameter_accuracy(case["prediction"], case["gold"])
        gold = steps_of(case["gold"])
        prediction = [Step(i, g.tool, "SUCCEEDED", True, p["args"], p["args"], {}, {}) for i, (g, p) in
                      enumerate(zip(gold, case["prediction"], strict=True))]
        inputs = {"@in.mask": (("mask",), "/data/correct.tif"), "@in.pre": (("pre",), "/d/x_pre.tif"),
                  "@in.post": (("post",), "/d/x_post.tif")}
        strict = parameter_metrics(gold, prediction, inputs, {}, variant="resolved")
        assert official == pytest.approx(case["expected"]) and strict["strict_par_acc"] < 1
    assert (ev.TAU_A, ev.TAU_R) == (1., .2)


@pytest.mark.anyio
async def test_rgold_official_strict_taxonomy_pipeline(gateway_case, monkeypatch):
    from pathlib import Path

    from ddagent.eval.official import official_run
    from ddagent.eval.strict import strict_run
    from ddagent.eval.taxonomy import add_taxonomy
    from ddagent.eval.to_dora import convert_run
    from tests.integration.test_rgold import execute, setup

    monkeypatch.setenv("DDA_SIGNING_SECRET", "s" * 48)
    c = gateway_case
    root = setup(c)
    source = c.paths.data_full / "tasks/t1_perception_and_assessment.json"
    sample = json.loads(source.read_text(encoding="utf-8"))[0]
    task = sample["tasks"][0]
    task.update(question="Synthetic evaluation", task_category="perception_and_assessment", task_category_code="T1",
                eval_spec={"area": "scalar_continuous", "ratio": "scalar_continuous", "missing": "scalar_continuous"})
    sample["input_data"] = {"pre_image": {"image_path": "pre_opt.tif", "pixel_size_m": .3}}
    source.unlink()
    (source.parent / (TASKS["t1"] + ".json")).write_text(json.dumps([sample]), encoding="utf-8")
    project = Path(__file__).resolve().parents[2]
    for run_id in ("reference", "candidate"):
        await execute(root, run=run_id)
        convert_run(project, run_id, "dev", paths_config=root / "paths.yaml")
        official_run(project, run_id, "resolved", paths_config=root / "paths.yaml")
        strict_run(project, run_id, paths_config=root / "paths.yaml")
    result = json.loads(add_taxonomy(project, "candidate", "reference", paths_config=root / "paths.yaml").read_text(encoding="utf-8"))
    row = result["questions"][0]
    assert row["taxonomy"]["official"]["task_score"] < 1
    # The unchanged official scorer treats None/None as agreement; the failed
    # original field and failed R-gold field therefore satisfy 04 §7.4.
    assert row["taxonomy"]["category"] == "perception"
    assert row["taxonomy"]["reference_field_match"]["missing"] == 1
    assert row["taxonomy"]["reference_field_match"]["area"] == 1
    assert "not a perfect" in result["taxonomy_reference"]["notice"]
