"""Execute Appendix C against the actual upstream metric; never copy its scorer."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from ddagent.data.io import publish_files
from ddagent.eval.runtime import DORA_ROOT, child_environment, source_provenance
from ddagent.timeutil import utc_now_iso


def cases() -> list[dict]:
    def trajectory(args):
        return [{"call": "ras.area", "args": args, "obs": {}}]

    base = {"mask_path": "/data/correct.tif", "classes": [3], "pixel_size_m": 0.3}
    variants = [
        ("classes [2]", {"classes": [2]}, 1.0),
        ("classes [4]", {"classes": [4]}, 1.0),
        ("gsd 0.5", {"pixel_size_m": 0.5}, 1.0),
        ("gsd 1.36", {"pixel_size_m": 1.36}, 1.0),
        ("other raw path", {"mask_path": "/data/other_post.tif"}, 1.0),
        ("all wrong", {"mask_path": "/data/other_post.tif", "classes": [2], "pixel_size_m": 0.5}, 1.0),
        ("classes [1]", {"classes": [1]}, 2 / 3),
    ]
    result = [{"name": name, "gold": trajectory(base.copy()), "prediction": trajectory({**base, **args}),
               "expected": expected} for name, args, expected in variants]
    pre, post, mask = "/d/x_pre.tif", "/d/x_post.tif", "/tmp/q/seg_building_damage_mask_abc123.tif"
    gold = [{"call": "seg.building_damage", "args": {"pre_image_path": pre, "post_image_path": post},
             "obs": {"mask_path": mask}},
            {"call": "ras.area", "args": {"mask_path": mask, "classes": [3], "pixel_size_m": 0.3}, "obs": {}}]
    swapped = [{**gold[0], "args": {"pre_image_path": post, "post_image_path": pre}}, gold[1]]
    result.append({"name": "pre/post swapped", "gold": gold, "prediction": swapped, "expected": 1.0})
    return result


def _worker() -> None:
    """Child entrypoint: import and call the genuine module in the pinned tree."""
    from dora import evaluation

    request = json.load(sys.stdin)
    measured = [{**case, "measured": evaluation.metric_parameter_accuracy(case["prediction"], case["gold"])}
                for case in request]
    json.dump({"evaluation_module": str(Path(evaluation.__file__).resolve()),
               "tau_r": evaluation.TAU_R, "tau_a": evaluation.TAU_A,
               "torch_imported": "torch" in sys.modules, "cases": measured}, sys.stdout)


def run_np001(out_file: str | Path) -> dict:
    provenance = source_provenance()
    with tempfile.TemporaryDirectory(prefix="np001_") as directory:
        env = child_environment(Path(directory))
        completed = subprocess.run([sys.executable, "-B", "-c", "from ddagent.eval.np001 import _worker; _worker()"],
                                   input=json.dumps(cases()), env=env, cwd=directory, capture_output=True,
                                   text=True, encoding="utf-8", timeout=60)
    if completed.returncode != 0:
        raise ValueError("N-P0-01 official metric subprocess failed; no log published")
    measured = json.loads(completed.stdout)
    if Path(measured["evaluation_module"]) != (DORA_ROOT / "dora/evaluation.py").resolve():
        raise ValueError("N-P0-01 imported an unexpected evaluator")
    expected_cases = cases()
    if len(measured["cases"]) != len(expected_cases):
        raise ValueError("N-P0-01 returned incomplete cases")
    for case, expected in zip(measured["cases"], expected_cases, strict=True):
        if {k: v for k, v in case.items() if k != "measured"} != expected:
            raise ValueError("N-P0-01 case provenance mismatch")
        case["matches_expected"] = abs(case["measured"] - case["expected"]) <= 1e-12
    report = {**provenance, **measured, "generated_at": utc_now_iso(),
              "notice": "Upstream known leniency regression, not this project's desired parameter semantics.",
              "synthetic_only": True,
              "all_match": all(case["matches_expected"] for case in measured["cases"])}
    # A readable JSON log (despite the required .txt suffix) for manual review.
    publish_files({Path(out_file): (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")})
    if not report["all_match"]:
        raise ValueError("N-P0-01 measured results differ from Appendix C; inspect the log")
    return report
