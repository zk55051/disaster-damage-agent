"""Build a case report inside the gateway's existing answer transaction."""

import re
import time
from collections.abc import Callable
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from ddagent.data.io import read_json
from ddagent.data.scalar_constants import extract_scalar_constants
from ddagent.gateway.evidence import public_tree, scope_of, signed_url
from ddagent.gateway.sessions import SessionStore
from ddagent.guards.answer import effective_args, is_number
from ddagent.hashing import sha256_bytes, sha256_file_uncached
from ddagent.ledger import store as disk
from ddagent.ops.redact import redact
from ddagent.product.brand import PRODUCT_NAME
from ddagent.product.fields import display_number, model_reply_status
from ddagent.product.report_views import report_view
from ddagent.raster.overlay import render_overlay, render_scene_preview
from ddagent.schemas.calls import ToolCallRecord
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.public_task import PublicTask
from ddagent.schemas.replay import EnvSnapshot
from ddagent.schemas.session import InputRecord, Session
from ddagent.schemas.submit import SubmitRecord

# Fixed DORA v1.1, perception.py:252–254,264 (optical seg.building_damage).
LEVELS = (("1", "intact", "完好"), ("2", "partially damaged", "部分损毁"), ("3", "totally destroyed", "完全毁坏"))
DEMO_NOTE = "演示影像来自开发集 xBD 数据，用于展示流程，未验证跨域精度"
TEMPLATE_DIR = Path(__file__).parents[1] / "gateway" / "templates"
TEMPLATE_SHA = sha256_bytes((TEMPLATE_DIR / "damage_report.html.j2").read_bytes()
                           + Path(__file__).with_name("report_views.py").read_bytes() + PRODUCT_NAME.encode())
TEMPLATE = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=True, undefined=StrictUndefined,
).get_template("damage_report.html.j2")


def _mask(artifacts: dict[str, Artifact], calls: list[ToolCallRecord], inputs: dict[str, InputRecord]) -> Artifact | None:
    expected = {role + "_path": (r.handle, r.sha256) for role, r in inputs.items()}
    expected_classes = {code: en for code, en, _ in LEVELS}
    for call in calls:
        if call.tool != "seg.building_damage":
            continue
        for handle in call.outputs:
            artifact = artifacts.get(handle)
            if (artifact and artifact.kind == "raster_mask" and artifact.class_schema == expected_classes
                    and artifact.call_id == call.call_id and artifact.producer.tool == call.tool
                    and {e.param: (e.handle, e.sha256) for e in artifact.inputs} == expected):
                return artifact
    return None


def _statistics(calls: list[ToolCallRecord], mask: Artifact | None, artifacts: dict[str, Artifact],
                gsd: float) -> tuple[dict, dict[str, Artifact]]:
    """Project one verified mask into the fixed report schema, irrespective of Agent answer values."""
    values, used = {}, {}
    if mask is None:
        return values, used
    used[mask.handle] = mask
    for call in calls:
        if call.tool not in {"ras.area", "ras.vectorize"} or call.step_idx <= mask.producer.step_idx:
            continue
        args = effective_args(call)
        raw = call.raw_output or {}
        classes = args.get("classes")
        if (call.llm_raw_args.get("mask_path") != mask.handle or not isinstance(classes, list)
                or not all(type(i) is int for i in classes) or not classes):
            continue
        if args.get("mask_path") not in {mask.path, mask.handle}:
            continue
        if call.tool == "ras.area":
            gsd_arg = args.get("pixel_size_m")
            if not is_number(gsd_arg) or gsd_arg != gsd:
                continue
            if len(classes) == 1 and classes[0] in (1, 2, 3):
                field = f"level_{classes[0]}_area_m2"
            elif sorted(classes) == [2, 3]:
                field = "total_damaged_area_m2"
            else:
                continue
            key, item = "area_m2", mask
            if not is_number(raw.get(key)) or raw[key] < 0:
                continue
        else:
            if len(classes) != 1 or classes[0] not in (1, 2, 3):
                continue
            field, key = f"level_{classes[0]}_count", "count"
            item = artifacts.get(f"@s{call.step_idx}.vector_path")
            if (not item or item.handle not in call.outputs or item.call_id != call.call_id
                    or item.kind != "vector" or item.feature_count != raw.get(key) or type(raw.get(key)) is not int
                    or not any(edge.param == "mask_path" and edge.handle == mask.handle and edge.sha256 == mask.sha256
                               for edge in item.inputs)):
                continue
        used[item.handle] = item
        values[field] = {"value": raw[key], "ref": f"@s{call.step_idx}.{key}", "tool": call.tool,
                         "classes": classes, "file": item.handle, "sha256": item.sha256}
    return values, used


def _trips(calls: list[ToolCallRecord], values: dict, submission: SubmitRecord, question: str) -> dict | None:
    """Follow explicit scalar source references to an area on this report's mask."""
    refs = submission.evidence or {}
    trip = next((c for c in calls if c.tool == "logi.truck_trips" and
                 refs.get("truck_trips_count") == f"@s{c.step_idx}.trips_required"), None)
    if not trip:
        return None
    volume = next((c for c in calls if c.tool == "calc.volume" and c.step_idx < trip.step_idx and
                   trip.llm_raw_args.get("volume_m3") == f"@s{c.step_idx}.volume_m3"), None)
    if not volume:
        return None
    area = next((v for k, v in values.items() if k.endswith("_area_m2") and
                 v["ref"] == volume.llm_raw_args.get("area_m2")), None)
    depth = effective_args(volume).get("depth_m")
    capacity = effective_args(trip).get("capacity_m3")
    count = (trip.raw_output or {}).get("trips_required")
    if not area or not all(is_number(v) and v > 0 for v in (depth, capacity)) or type(count) is not int or count < 0:
        return None
    # The case UI uses these two short Chinese labels alongside the longer
    # preparation grammar. Its exclusions for ranges/approximations still apply.
    public_text = re.sub(r"(?<!瓦砾)(?<!废墟)(?<!碎屑)堆积深度", "瓦砾堆积深度", question)
    public_text = re.sub(r"每车(?=\s*[0-9])", "卡车容量", public_text)
    try:
        stated = {row["role"]: row["value"] for row in extract_scalar_constants(public_text)}
    except ValueError:
        return None
    if stated.get("depth_m") != depth or stated.get("capacity_m3") != capacity:
        return None
    return {"value": count, "ref": refs["truck_trips_count"], "area_ref": area["ref"],
            "volume_ref": f"@s{volume.step_idx}.volume_m3", "depth_m": depth, "capacity_m3": capacity,
            "sha256": area["sha256"]}


def _bound_file(root: Path, path: str, expected: str) -> Path:
    source = disk.child(root, *Path(path).relative_to(root).parts)
    if sha256_file_uncached(source) != expected:
        raise ValueError("report source changed since its receipt")
    return source


def build(store: SessionStore, session: Session, task: PublicTask, submission: SubmitRecord,
          env: EnvSnapshot) -> str:
    case = task.metadata["case"]
    if (case["case_id"] != task.sample_id or session.task_id != task.task_id
            or task.task_id != case["case_id"] + "_task0" or session.group != "DEMO" or session.profile != "base"):
        raise ValueError("case report scope mismatch")
    token, attempt = session.session, store.directory(session)
    directory = disk.child(attempt, "evidence")
    directory.mkdir(exist_ok=False)
    inputs = {r.role: r for r in store.inputs[token] if r.role in {"pre_image", "post_image"}}
    if set(inputs) != {"pre_image", "post_image"}:
        raise ValueError("case needs two input receipts")
    history = [c for c in store.calls[token] if c.scope == scope_of(session)]
    calls = [c for c in history if c.status == "SUCCEEDED"]
    artifacts = store.artifacts[token]
    mask = _mask(artifacts, calls, inputs)
    values, used = _statistics(calls, mask, artifacts, case["gsd_m"])
    downloads, pictures, paths = {}, {}, {}
    for role, record in inputs.items():
        source = _bound_file(store.paths.data_public, record.abs_path, record.sha256)
        paths[role] = source
        path = disk.child(directory, role + ".png")
        render_scene_preview(source, path)
        downloads[path.name] = {"filename": path.name, "sha256": sha256_file_uncached(path)}
        pictures[role] = path.name
    if mask:
        path = disk.child(directory, "overlay.png")
        render_overlay(paths["post_image"], _bound_file(attempt, mask.path, mask.sha256), path, max_side=1024)
        downloads[path.name] = {"filename": path.name, "sha256": sha256_file_uncached(path)}
        pictures["overlay"] = path.name
    evidence_files = {}
    for handle, art in used.items():
        path = _bound_file(attempt, art.path, art.sha256)
        key = f"step-{art.producer.step_idx}-{art.output_key}{path.suffix.lower()}"
        downloads[key] = {"artifact": handle, "sha256": art.sha256}
        evidence_files[handle] = {"download": key, "sha256": art.sha256, "step": art.producer.step_idx}
    def clean(value: str) -> str:
        cleaned = redact(public_tree(value, store, session))
        return re.sub(r"\bs-[0-9a-f]{16}\b", "[已隐藏]", cleaned)

    audit = []
    for call in history:
        for e in [*call.shadow_events, *(e for e in call.guard_events if e.check in {"Q3", "Q4"})]:
            audit.append({"step": call.step_idx, "check": e.check, "code": e.code, "action": e.action})
    for e in submission.shadow_events:
        audit.append({"step": "提交", "check": e.check, "code": e.code, "action": e.action})
    write_failed = any(e.check == "Q5" and e.action == "reject" for c in history for e in c.guard_events)
    summary = submission.answer.get("model_summary")
    question_path = disk.child(attempt, "case_question.json")
    question = read_json(question_path)["question"] if question_path.exists() else ""
    receipt = {"schema": "case-report-v1", "case_id": case["case_id"], "name": clean(case["name"]),
               "source": clean(case["source"]), "demo_xbd": case["demo_xbd"], "gsd_m": case["gsd_m"],
               "weight_sha256": case["weight_sha256"], "dora_commit": env.dora_commit,
               "created_at": submission.at, "complete": len(values) == 7 and not write_failed,
               "write_failed": write_failed, "levels": LEVELS, "measurements": values,
               "trips": _trips(calls, values, submission, question),
               "summary": clean(summary) if isinstance(summary, str) else "",
               "inputs": {k: v.sha256 for k, v in inputs.items()}, "pictures": pictures,
               "files": evidence_files, "audit": audit}
    path = disk.child(directory, "receipt.json")
    disk.write_json(path, receipt)
    downloads[path.name] = {"filename": path.name, "sha256": sha256_file_uncached(path)}
    disk.write_json(disk.child(directory, "downloads.json"), downloads)
    exp = int(time.time()) + store.gateway.auth.signed_url_ttl_s
    return f"http://127.0.0.1:{store.gateway.server.port}" + signed_url(store.gateway, f"/reports/{token}", exp)


def render(report: dict, urls: dict[str, str], images: dict[str, str], receipt_sha: str, *, printing: bool,
           review: dict | None = None, review_sha: str | None = None, accuracy: dict | None = None,
           health: dict | None = None, priorities: list[dict] | None = None, view: dict | None = None,
           nonce: str | None = None) -> str:
    text_status = None
    if not report["write_failed"] and not report["measurements"] and not report["trips"]:
        text_status = model_reply_status(report["summary"].strip())
    labels = {}
    for stat in report["measurements"].values():
        if stat["tool"] == "ras.vectorize":
            labels[stat["file"]] = f"等级 {stat['classes'][0]} 矢量"
    downloads = {}
    for handle, item in report["files"].items():
        label = labels.get(handle, "损毁掩膜" if handle.endswith(".mask_path") else "损毁区域矢量")
        extension = Path(item["download"]).suffix[1:].upper()
        downloads[handle] = f"{label} {'GeoJSON' if extension == 'GEOJSON' else extension}"
    return TEMPLATE.render(r=report, urls=urls, images=images, receipt_sha=receipt_sha, printing=printing,
                           downloads=downloads, review=review, review_sha=review_sha, accuracy=accuracy,
                           health=health, priorities=priorities, product_name=PRODUCT_NAME,
                           v=view or report_view(report, receipt_sha, health, None, None, priorities, {}),
                           nonce=nonce,
                           demo_note=DEMO_NOTE, display_number=display_number, text_status=text_status)


def routes(config, lookup_store: Callable[[str], SessionStore | None]):
    from ddagent.product.report_http import report_routes
    return report_routes(config, lookup_store)
