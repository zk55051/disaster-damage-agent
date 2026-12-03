"""Verify N17 probabilities against the frozen N09 dev masks, on the native CUDA device."""

import argparse
import io
import json
import os
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from ddagent.hashing import sha256_bytes
from ddagent.hashing import sha256_file_uncached as sha
from ddagent.ledger import store as disk
from ddagent.product.cases import WEIGHT, CaseRegistry
from ddagent.product.confidence import (
    DORA_COMMIT,
    PixelMismatch,
    confidence_identity,
    load_fixed_model,
    publish_probabilities,
    require_matching_mask,
)
from ddagent.timeutil import utc_now_iso

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_bytes())


def checked(path, expected):
    if not path.is_file() or sha(path) != expected:
        raise ValueError(f"input identity changed: {path.name}")
    return path


def gpu_exclusion(window):
    # Follow docs/27 §14. A stale socket timeout cannot certify the other window closed.
    closure = window / "shutdown.json"
    closed = read(closure) if closure.is_file() else {}
    if not all(closed.get(k) is True for k in ("gateway_job_stopped", "tunnel_job_stopped", "port_closed")):
        raise RuntimeError("N14c closure has not been verified")
    code = """
$ErrorActionPreference='Stop'
$services=@(Get-CimInstance Win32_Process -Filter "Name = 'python.exe' or Name = 'pythonw.exe' or Name = 'uvicorn.exe'" |
  Where-Object { $_.CommandLine -match 'dora\\.tools\\.perception|ddagent.+gateway|uvicorn.+ddagent' })
$listeners=@([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
  Where-Object Port -eq 8080)
Write-Output ("{0},{1}" -f $services.Count,$listeners.Count)
"""
    counts = subprocess.run(["powershell.exe", "-NoProfile", "-Command", code], check=True, capture_output=True,
                            timeout=25, text=True).stdout.strip()
    if counts != "0,0":
        raise RuntimeError("gateway or DORA perception is active")
    return {"checked_utc": utc_now_iso(), "method": "CIM process + OS TCP listener counts",
            "conflicting_processes": 0, "localhost_8080_listeners": 0, "closure_sha256": sha(closure)}


def inputs(prep, image_root, checkpoints, demo_registry):
    n09 = prep / "N09"
    plan_path = checked(n09 / "plan.lock.json", sha(ROOT / "configs/n09_seg_accuracy_plan.lock.json"))
    plan = read(plan_path)
    if plan["dora_commit"] != DORA_COMMIT:
        raise ValueError("wrong DORA commit")
    checked(checkpoints / WEIGHT, plan["weight_sha256"])
    allowed = read(checked(n09 / "A/whitelist.json", plan["whitelist_sha256"]))["tiles"]
    main = read(checked(n09 / "A/main_whitelist.json", plan["main_whitelist_sha256"]))["tiles"]
    source = {r["tile"]: r for r in allowed}
    native = {r["tile"]: r for r in read(n09 / "C/native01/inference.json") if r["main"]}
    if len(main) != 17 or set(native) != {r["tile"] for r in main}:
        raise ValueError("frozen main sample differs from archived native run")
    registry = CaseRegistry(demo_registry)
    demos = {}
    for case_id in registry.ids():
        case = registry.open(case_id)
        ident = confidence_identity(case)
        demos[ident["pre_sha256"], ident["post_sha256"]] = case
    reviewed = {}
    for row in main:
        tile = row["tile"]
        refs = source[tile]["images"]
        paths = {}
        for phase in ("pre", "post"):
            ref = refs[phase]
            path = (image_root / ref["path"]).resolve(strict=True)
            if not path.is_relative_to(image_root / "xbd_agent_benchv1" / phase):
                raise ValueError("image is outside the frozen dev image directory")
            paths[phase] = checked(path, ref["sha256"])
        entry = native[tile]
        reference = entry["hot"]
        mask = Path(reference["mask"]).resolve(strict=True)
        if (not mask.is_relative_to((n09 / "C/native01/runtime").resolve()) or
                entry["cold"]["mask_sha256"] != reference["mask_sha256"]):
            raise ValueError("native cold/hot mask or path identity changed")
        checked(mask, reference["mask_sha256"])
        case = demos.get((refs["pre"]["sha256"], refs["post"]["sha256"]))
        if case is not None:
            # The N10 replacement and retained N08 case are identified by native input bytes.
            expected = (read(prep / "N10/A/acceptance.json")["mask_sha256"]
                        if case.case_id == read(prep / "N10/A/registration-desktop.json")["case_id"]
                        else plan["inference"]["n08_mask_sha256"]["florence"])
            if reference["mask_sha256"] != expected:
                raise ValueError("demo receipt and frozen N09 reference differ")
        reviewed[tile] = (paths, refs, mask, case)
    if len(demos) != 2 or sum(row[3] is not None for row in reviewed.values()) != 2:
        raise ValueError("the two currently registered demo image pairs were not both found")
    return reviewed, plan


def save_npy(path, values):
    stream = io.BytesIO()
    np.save(stream, values, allow_pickle=False)
    data = stream.getvalue()
    disk.write_bytes(path, data)
    return sha256_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prep", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--checkpoints", type=Path, required=True)
    parser.add_argument("--demo-registry", type=Path, required=True)
    parser.add_argument("--n14c-window", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(exist_ok=True, parents=True)
    candidates, plan = inputs(args.prep.resolve(), args.images.resolve(), args.checkpoints.resolve(),
                              args.demo_registry.resolve())
    from ddagent.product import confidence

    fingerprint = {"dora_commit": DORA_COMMIT, "weight_sha256": plan["weight_sha256"],
                   "n09_plan_sha256": sha(args.prep / "N09/plan.lock.json"),
                   "inference_code_sha256": sha(Path(confidence.__file__).with_name("dora_compat.py")),
                   "cache_code_sha256": sha(Path(confidence.__file__)), "verification_script_sha256": sha(Path(__file__))}
    demo_ids = {tile: item[3].case_id for tile, item in candidates.items() if item[3]}
    if args.preflight:
        disk.write_json(out / "pixel-gate-preflight.json",
                        {"utc": utc_now_iso(), "verified_input_pairs": len(candidates), "demos": demo_ids,
                         "read_labels": False, "model_loaded": False, **fingerprint})
        return

    ledger = out / "pixel-gate.json"
    if ledger.exists():
        raise FileExistsError("previous attempt exists; retain its receipt and select a new output")
    receipt = {"complete": False, "tiles": [], "demos": demo_ids, "device": "cuda:0", **fingerprint}
    disk.write_json(ledger, receipt)
    receipt["initial_exclusion"] = gpu_exclusion(args.n14c_window)
    os.environ.update(CUDA_VISIBLE_DEVICES="0", NO_ALBUMENTATIONS_UPDATE="1")
    import torch

    from ddagent.product.dora_compat import building_probabilities

    if not torch.cuda.is_available():
        raise RuntimeError("native GPU 0 unavailable")
    receipt["device_name"] = torch.cuda.get_device_name(0)
    model = load_fixed_model(args.checkpoints, ROOT / "third_party/DORA")
    maps = out / "maps"
    maps.mkdir(exist_ok=False)
    demo_maps = {}
    for tile, (paths, refs, mask, case) in sorted(candidates.items(), key=lambda item: (item[1][3] is None, item[0])):
        gate = {"tile": tile, "main": True, "gpu_exclusion": gpu_exclusion(args.n14c_window),
                "case_id": case.case_id if case else None, "mask_sha256": sha(mask),
                "pre_sha256": refs["pre"]["sha256"], "post_sha256": refs["post"]["sha256"],
                "shape": None, "argmax_mismatch_pixels": None}
        probabilities = building_probabilities(model, checked(paths["pre"], gate["pre_sha256"]),
                                              checked(paths["post"], gate["post_sha256"]), "cuda", out)
        with Image.open(mask) as image:
            native_mask = np.asarray(image)
        gate["shape"] = list(native_mask.shape)
        try:
            require_matching_mask(probabilities, native_mask)
        except PixelMismatch as error:
            receipt["tiles"].append(dict(gate, argmax_mismatch_pixels=error.pixels, status="failed"))
            receipt.update(stop_reason=str(error), stopped_utc=utc_now_iso())
            disk.write_json(ledger, receipt)
            raise
        gate["argmax_mismatch_pixels"] = 0
        score_file = maps / (tile + "-confidence.npy")
        mask_file = maps / (tile + "-argmax.npy")
        gate.update(confidence_file=score_file.relative_to(out).as_posix(),
                    confidence_sha256=save_npy(score_file, probabilities.max(axis=0)),
                    argmax_file=mask_file.relative_to(out).as_posix(),
                    argmax_sha256=save_npy(mask_file, probabilities.argmax(axis=0).astype(np.uint8)),
                    checked_pixels=int(native_mask.size), status="pass")
        if case:
            demo_maps[tile] = (case, probabilities)
        receipt["tiles"].append(gate)
        disk.write_json(ledger, receipt)
        print(f"{len(receipt['tiles'])}/17, {gate['argmax_mismatch_pixels']} differing pixels", flush=True)
    checked(Path(confidence.__file__).with_name("dora_compat.py"), fingerprint["inference_code_sha256"])
    checked(Path(confidence.__file__), fingerprint["cache_code_sha256"])
    checked(Path(__file__), fingerprint["verification_script_sha256"])
    checked(args.checkpoints / WEIGHT, fingerprint["weight_sha256"])
    receipt["demo_sidecars"] = {}
    for tile, (case, probabilities) in demo_maps.items():
        identity = confidence_identity(case)
        refs = candidates[tile][1]
        if (identity["pre_sha256"] != refs["pre"]["sha256"] or identity["post_sha256"] != refs["post"]["sha256"]
                or identity["weight_sha256"] != fingerprint["weight_sha256"]):
            raise ValueError("demo inputs changed before publishing sidecar")
        receipt["demo_sidecars"][tile] = publish_probabilities(case, identity, probabilities, "cuda")
    receipt.update(complete=True, completed_utc=utc_now_iso())
    disk.write_json(ledger, receipt)


if __name__ == "__main__":
    main()
