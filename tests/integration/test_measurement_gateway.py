"""Exercise table receipts, retries, empty branches and forged output rejection."""

import csv
import json
import time
from pathlib import Path

import httpx
import pytest
from starlette.applications import Starlette

from ddagent.gateway.evidence import routes, signed_url
from ddagent.gateway.sessions import NewSession, SessionStore
from ddagent.hashing import sha256_file_uncached
from tests.helpers.measurement_v2 import measurement_vector, setup

pytestmark = pytest.mark.anyio


async def session(case, pixel):
    if pixel:
        path = case.paths.public_tasks / "dev/synthetic_0_task0.json"
        task = json.loads(path.read_text(encoding="utf-8"))
        for role in ("pre_image", "post_image"):
            task["input_handles"][f"@in.{role}.image_path"]["rel_path"] = "post_opt.png"
        path.write_text(json.dumps(task), encoding="utf-8")
    state, _ = await case.store.create(NewSession(run_id="measure", task_id="synthetic_0_task0", group="G3"))
    return state


@pytest.mark.parametrize("mode", ["length", "perimeter"])
@pytest.mark.parametrize("pixel", [True, False])
@pytest.mark.parametrize("empty", [True, False])
async def test_actual_table_receipt_replay_and_reload(gateway_case, mode, pixel, empty):
    case = setup(gateway_case)
    state = await session(case, pixel)
    await case.bridge.start()
    try:
        vector = await measurement_vector(case, state, mode, empty=empty)
        args = {"session": state.session, "vector_path": vector, "pixel_size_m": .8}
        result = await case.executor.handle_call(f"vec_{mode}", args)
        assert result["status"] == "ok", result
        entry = case.store.calls[state.session][-1]
        record = case.store.artifacts[state.session][result["artifacts"][0]["handle"]]
        assert record.kind == "table" and record.format == "CSV" and record.feature_count is None
        assert not record.file_georeferenced and record.inputs[0].handle == vector
        assert record.valid_empty == empty and record.sha256 == sha256_file_uncached(record.path)
        assert ("table_path" in entry.raw_output) != empty
        assert ("table_path" in result["result"]) != empty
        with Path(record.path).open(encoding="utf-8", newline="") as stream:
            rows = csv.DictReader(stream)
            assert {"id", f"{mode}_m"} <= set(rows.fieldnames)
            values = [float(row[f"{mode}_m"]) for row in rows]
        assert bool(values) != empty
        assert sum(values) == pytest.approx(result["result"][f"total_{mode}_m"])
        if pixel:
            assert entry.resolved_args["pixel_size_m"] == .3
        again = await case.executor.handle_call(f"vec_{mode}", args)
        assert again == result and case.store.calls[state.session][-1].status == "REPLAYED"
        await case.store.close(state.session, "done")
        restored = SessionStore(case.config, case.paths)
        restored.load()
        assert restored.artifacts[state.session][record.handle] == record
    finally:
        await case.bridge.stop()


async def test_table_signed_download_checks_file_hash(gateway_case, monkeypatch):
    monkeypatch.setenv("DDA_SIGNING_SECRET", "synthetic-download-secret-" * 3)
    case = setup(gateway_case)
    state = await session(case, True)
    await case.bridge.start()
    try:
        vector = await measurement_vector(case, state, "perimeter")
        measured = await case.executor.handle_call("vec_perimeter", {"session": state.session, "vector_path": vector})
        assert measured["status"] == "ok", measured
        table = case.store.artifacts[state.session][measured["result"]["table_path"]]
        # Submit the synthetic task's actual area. The perimeter CSV can be downloaded alongside it.
        mask = case.store.artifacts[state.session][vector].inputs[0].handle
        area = await case.executor.handle_call("ras_area", {"session": state.session, "mask_path": mask,
                                                           "pixel_size_m": .3, "classes": [3]})
        assert area["status"] == "ok", area
        key = "area_m2"
        submitted = await case.executor.handle_call("task_submit_answer", {"session": state.session,
            "answer": {"area": area["result"][key]}, "evidence": {"area": f"@s{area['step']}.{key}"}})
        assert submitted["status"] == "ok" and submitted["result"]["verdict"] == "accepted", submitted
        url = signed_url(case.config, f"/artifacts/{state.session}/{table.handle}", int(time.time()) + 120)
        app = Starlette(routes=routes(case.store))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
            response = await http.get(url)
            assert response.status_code == 200 and response.content == Path(table.path).read_bytes()
            assert (await http.get(url.replace("sig=", "sig=0"))).status_code == 403
            Path(table.path).write_bytes(b"altered")
            assert (await http.get(url)).status_code == 404
    finally:
        await case.bridge.stop()


@pytest.mark.parametrize("fault", ["sum", "row", "id", "duplicate_column", "missing_row", "extra_row", "missing_file", "empty"])
async def test_forged_measurement_has_no_receipt(gateway_case, monkeypatch, fault):
    case = setup(gateway_case)
    state = await session(case, True)
    await case.bridge.start()
    try:
        vector = await measurement_vector(case, state, "perimeter")
        native = case.bridge._execute
        def forged(tool, args, *rest):
            raw = native(tool, args, *rest)
            if fault == "sum":
                raw["total_perimeter_m"] += 1
            elif fault == "empty":
                return {"tool": tool, "total_perimeter_m": 0., "vector_path": args["vector_path"],
                        "count": 0, "note": "Empty input; no features to measure."}
            else:
                path = Path(raw["table_path"])
                if fault == "missing_file":
                    path.unlink()
                    return raw
                with path.open(encoding="utf-8", newline="") as stream:
                    rows = list(csv.reader(stream))
                if fault == "row":
                    rows[1][rows[0].index("perimeter_m")] = "nan"
                elif fault == "id":
                    rows[1][rows[0].index("id")] = "wrong"
                elif fault == "duplicate_column":
                    rows[0].append(rows[0][0])
                elif fault == "missing_row":
                    rows.pop()
                else:
                    rows.append(rows[1])
                with path.open("w", encoding="utf-8", newline="") as stream:
                    csv.writer(stream).writerows(rows)
            return raw
        monkeypatch.setattr(case.bridge, "_execute", forged)
        result = await case.executor.handle_call("vec_perimeter", {"session": state.session, "vector_path": vector})
        assert result["status"] == "failed" and result["error"]["code"] == "E-16", result
        assert case.store.calls[state.session][-1].outputs == []
    finally:
        await case.bridge.stop()
