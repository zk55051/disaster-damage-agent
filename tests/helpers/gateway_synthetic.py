"""Synthetic gateway setup shared by subprocess integration and manual probes."""

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def setup(root: Path, port: int, *, checkpoint: bool = False) -> Path:
    from ddagent.data.io import json_bytes
    from ddagent.data.roots import build_public_root
    from ddagent.hashing import sha256_text

    root.mkdir(parents=True, exist_ok=True)
    source = root / "resources"
    (source / "images").mkdir(parents=True)
    (source / "checkpoints").mkdir()
    if checkpoint:
        (source / "checkpoints/seg_building_damage.safetensors").write_bytes(b"fabricated test checkpoint")
    for name in ("pre_opt.tif", "post_opt.tif", "post_opt.png", "post_sar.tif", "post_opt_48.tif"):
        shutil.copyfile(REPO / "tests/fixtures/rasters" / name, source / "images" / name)
    shutil.copyfile(REPO / "tests/fixtures/osm_hospitals.geojson", source / "images/osm.geojson")
    build_public_root(source, root / "public")
    paths = {name: str(root / name) for name in
             ("data_full", "gold_root", "public_tasks", "runs_root", "cache_root",
              "bridge_tmp", "eval_root", "artifacts", "event_split", "preregistration")}
    paths["data_public"] = str(root / "public")
    paths_file = root / "paths.yaml"
    paths_file.write_text(yaml.safe_dump(paths), encoding="utf-8")
    config = yaml.safe_load((REPO / "configs/gateway.example.yaml").read_text(encoding="utf-8"))
    config.update(paths_config=str(paths_file), contracts=str(REPO / "configs/tool_contracts.json"),
                  whitelist=str(root / "absent_whitelist.json"))
    config["server"].update(host="127.0.0.1", port=port, public_base_url=f"http://127.0.0.1:{port}")
    config["logging"]["dir"] = str(root / "logs")
    config_file = root / "gateway.yaml"
    config_file.write_text(yaml.safe_dump(config), encoding="utf-8")
    directory = root / "public_tasks/dev"
    directory.mkdir(parents=True)
    for index in range(3):
        task = {"schema_version": "1.0", "task_id": f"synthetic_{index}_task0",
                "sample_id": f"synthetic_{index}", "event_id": "synthetic", "split": "dev",
                "task_category": "synthetic", "task_category_code": "T1",
                "question": "Estimate synthetic destroyed area.", "answer_fields": {"area": "scalar_continuous"},
                "answer_format": {}, "metadata": {"input_data": {}}, "input_handles": {},
                "source_sha256": sha256_text("synthetic")}
        for role, name in (("pre_image", "pre_opt.tif"), ("post_image", "post_opt.tif"), ("osm", "osm.geojson")):
            handle = f"@in.{role}.image_path"
            task["metadata"]["input_data"][role] = {"image_path": handle, "modality": "optical",
                                                     "pixel_size_m": .3,
                                                     "timestamp": "2026-01-01T00:00:00Z" if role == "pre_image"
                                                     else "2026-02-01T00:00:00Z"}
            task["input_handles"][handle] = {"keypath": [role, "image_path"], "rel_path": name,
                                              "role": "vector_layer" if role == "osm" else role}
        (directory / f"synthetic_{index}_task0.json").write_bytes(json_bytes(task))
    return config_file


async def probe(url: str, output: Path | None = None):
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from ddagent.schemas.calls import Observation

    transcript = {"scope": "W / synthetic / loopback / FakeBridge"}
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + os.environ["DDA_ADMIN_TOKEN"]},
                                 timeout=30) as admin:
        response = await admin.post(url + "/admin/sessions", json={
            "run_id": "manual-synthetic", "task_id": "synthetic_0_task0", "group": "G2"})
        assert response.status_code == 201, response.text
        session = response.json()["session"]
        transcript["create"] = {"status": response.status_code, "attempt_id": response.json()["attempt_id"],
                                "profile": response.json()["profile"]}
        async with httpx.AsyncClient(headers={"Authorization": "Bearer " + os.environ["DDA_AGENT_TOKEN"]},
                                     timeout=30) as http:
            async with streamable_http_client(url + "/mcp", http_client=http) as (rx, tx, get_id):
                async with ClientSession(rx, tx) as client:
                    await client.initialize()
                    tools = (await client.list_tools()).tools
                    transcript["tools"] = [t.name for t in tools]
                    assert all("session" in t.inputSchema["required"] for t in tools)
                    transcript["transport_session_created"] = get_id() is not None
                    transcript["calls"] = []
                    for alias, args in [
                        ("seg_building_damage", {"pre_image_path": "@in.pre_image.image_path",
                                                 "post_image_path": "@in.post_image.image_path"}),
                        ("ras_area", {"mask_path": "@s0.mask_path", "pixel_size_m": .3, "classes": [3]}),
                        ("ledger_list_artifacts", {}), ("meta_inspect_scene", {})]:
                        result = await client.call_tool(alias, {"session": session, **args})
                        assert not result.isError and len(result.content) == 1
                        observation = json.loads(result.content[0].text)
                        Observation.model_validate(observation)
                        assert observation["status"] == "ok", observation
                        transcript["calls"].append(observation)
        closed = await admin.post(url + f"/admin/sessions/{session}/close", json={"reason": "done"})
        transcript["close"] = closed.json()
    text = json.dumps(transcript, ensure_ascii=False, indent=2)
    if output:
        output.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


async def lifecycle(config_file: Path, mode: str) -> None:
    from ddagent.config import load_gateway, load_paths
    from ddagent.contracts.loader import load_contracts
    from ddagent.dora_bridge.fake_bridge import FakeBridge
    from ddagent.gateway import app as module
    from ddagent.gateway.app import create_app

    config = load_gateway(config_file)
    paths = load_paths(config.paths_config)

    class Bridge(FakeBridge):
        stopped = False

        async def start(self):
            await super().start()
            if mode == "partial":
                raise RuntimeError("synthetic partial startup failure")

        async def stop(self):
            self.stopped = True
            await super().stop()

    bridge = Bridge(paths.bridge_tmp)
    if mode == "cache_recovery":
        from ddagent.gateway.executor import Executor
        from ddagent.gateway.sessions import NewSession, SessionStore
        store = SessionStore(config, paths)
        first, _ = await store.create(NewSession(run_id="cache_recovery", task_id="synthetic_0_task0", group="G2"))
        await bridge.start()
        executor = Executor(config, load_contracts(config.contracts), store, bridge)
        result = await executor.handle_call("seg_building_damage", {"session": first.session,
            "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
        assert result["status"] == "ok" and store.calls[first.session][0].cache_key
        await store.close(first.session, "done")
        await bridge.stop()
        def no_inference(*args):
            raise AssertionError("recovered cache must skip inference")
        bridge.fault = no_inference
    if mode == "recovery":
        from ddagent.gateway.sessions import NewSession, SessionStore
        store = SessionStore(config, paths)
        good, _ = await store.create(NewSession(run_id="recovery", task_id="synthetic_0_task0", group="G2"))
        await store.close(good.session, "done")
        stable = (store.directory(good) / "session.json").read_bytes()
        half = paths.runs_root / "recovery/synthetic_1_task0/a1"
        half.mkdir(parents=True)
        (half / "inputs.json").write_text("[]\n", encoding="utf-8")
    if mode == "cache":
        async def fail_cache(cache):
            raise RuntimeError("synthetic cache startup failure")
        module.load_cache_index = fail_cache
    app = create_app(config, paths, load_contracts(config.contracts), bridge)
    if mode in {"partial", "cache"}:
        try:
            async with app.router.lifespan_context(app):
                raise AssertionError("startup should fail")
        except RuntimeError as exc:
            assert "synthetic" in str(exc)
    else:
        async with app.router.lifespan_context(app):
            assert all(bridge.alive().values())
            if mode == "recovery":
                restored = app.state.sessions
                assert restored.get(good.session) == good
                assert (restored.directory(good) / "session.json").read_bytes() == stable
                state, _ = await restored.create(NewSession(run_id="recovery", task_id="synthetic_1_task0", group="G2"))
                assert state.attempt_id == "a1"
                assert len((paths.runs_root / "recovery/index.jsonl").read_text().splitlines()) == 1
            if mode == "cache_recovery":
                assert app.state.cache_index
                restored = app.state.sessions
                assert restored.get(first.session).state == "aborted"
                second, _ = await restored.create(NewSession(run_id="cache_recovery", task_id="synthetic_1_task0", group="G2"))
                result = await app.state.executor.handle_call("seg_building_damage", {"session": second.session,
                    "pre_image_path": "@in.pre_image.image_path", "post_image_path": "@in.post_image.image_path"})
                assert result["status"] == "ok" and restored.calls[second.session][0].metrics.cache_hit
                assert not restored.calls[second.session][0].executed
    assert bridge.stopped and not any(bridge.alive().values())
    assert not any(n == "ddagent.eval" or n.startswith("ddagent.eval.") or
                   n == "ddagent.data.gold" for n in sys.modules)
    print(json.dumps({"mode": mode, "stopped": bridge.stopped, "isolated_imports": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["setup", "probe", "lifecycle", "partial", "cache", "recovery", "cache_recovery"])
    parser.add_argument("target")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--checkpoint", action="store_true")
    args = parser.parse_args()
    if args.mode == "setup":
        print(setup(Path(args.target), args.port, checkpoint=args.checkpoint))
    elif args.mode == "probe":
        asyncio.run(probe(args.target, args.out))
    else:
        asyncio.run(lifecycle(Path(args.target), args.mode))
