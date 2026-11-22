"""Test-only process entry point; HTTP callers cannot enable fault injection.

The fixture selects this executable instead of the production CLI. Faults are
selected by synthetic run IDs known to these tests, never by tool parameters.
"""

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
import uvicorn

from ddagent.config import load_gateway, load_paths
from ddagent.contracts.loader import load_contracts
from ddagent.dora_bridge.fake_bridge import FakeBridge
from ddagent.gateway.app import create_app


def variants(root: Path) -> None:
    """Derive public-only synthetic variations before the child starts."""
    directory = root / "public_tasks/dev"
    original = json.loads((directory / "synthetic_0_task0.json").read_text(encoding="utf-8"))
    import copy
    for index, variant in enumerate(("no_gsd", "sar", "shape"), start=3):
        task = copy.deepcopy(original)
        task.update(task_id=f"synthetic_{index}_task0", sample_id=f"synthetic_{index}")
        if variant == "no_gsd":
            for role in ("pre_image", "post_image"):
                task["input_handles"][f"@in.{role}.image_path"]["rel_path"] = "post_opt.png"
                task["metadata"]["input_data"][role].pop("pixel_size_m")
        elif variant == "sar":
            task["metadata"]["input_data"]["post_image"]["modality"] = "sar"
            task["input_handles"]["@in.post_image.image_path"]["rel_path"] = "post_sar.tif"
        else:
            task["input_handles"]["@in.post_image.image_path"]["rel_path"] = "post_opt_48.tif"
        (directory / f"synthetic_{index}_task0.json").write_text(
            json.dumps(task), encoding="utf-8", newline="\n")


class MatrixBridge(FakeBridge):
    def __init__(self, root: Path):
        super().__init__(root, fault=self.hooks)
        self.accepted = root.parent / "accepted.jsonl"

    def hooks(self, tool, args, session):
        with self.accepted.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps({"tool": tool, "session_dir_id": session}) + "\n")
        if session.startswith("disconnect"):
            return {"slow": .7}
        if session.startswith("e06"):
            return {"stub": "synthetic CUDA out of memory"}
        if session.startswith("e10"):
            return {"crash": True}
        if session.startswith("e11timeout"):
            return {"slow": 2.0}
        if session.startswith("e14"):
            return {"missing_input_note": True}
        if session.startswith("e16missing"):
            return {"no_output_file": True}
        if session.startswith("stale"):
            # A failed a1 leaves a real old output; a2 reports it unchanged.
            return {"error_key": "synthetic failure after file write"} if session.endswith("__a1") else {}
        return {}

    def _segment(self, tool, args, directory):
        if directory.name.startswith("stale") and directory.name.endswith("__a2"):
            previous = directory.with_name(directory.name.removesuffix("a2") + "a1")
            return {"tool": tool, "mask_path": str(next(previous.glob("*.tif"))),
                    "classes": {1: "intact", 2: "partially damaged", 3: "totally destroyed"}}
        result = super()._segment(tool, args, directory)
        if directory.name.startswith(("e07", "e16shape", "e16dtype", "e16values", "e16old")):
            import rasterio
            path = Path(result["mask_path"])
            with rasterio.open(path) as source:
                profile, data = source.profile, source.read(1)
            if directory.name.startswith("e07"):
                data[:] = 0
            elif directory.name.startswith("e16shape"):
                data = data[:32, :32]
                profile.update(width=32, height=32)
            elif directory.name.startswith("e16dtype"):
                data = data.astype(np.uint16)
                profile.update(dtype="uint16")
            elif directory.name.startswith("e16values"):
                data[0, 0] = 9
            with rasterio.open(path, "w", **profile) as target:
                target.write(data, 1)
            if directory.name.startswith("e16old"):
                os.utime(path, (1, 1))
        return result

    def _execute(self, tool, args, directory, hooks):
        if directory.name.startswith("e08") and tool == "vec.connected_components":
            # Exact fallback envelope (analysis.py L1941–1950), injected to
            # exercise Q4 independently of P4's vector-input enforce policy.
            return {"tool": tool, "count": 1, "mask_path": args["vector_path"],
                    "mode": "raster", "vector_error": "synthetic vector reader failure"}
        return super()._execute(tool, args, directory, hooks)

    async def call(self, tool, args, session_dir_id, timeout_s):
        if session_dir_id.startswith("e11timeout"):
            timeout_s = min(timeout_s, .05)
        return await super().call(tool, args, session_dir_id, timeout_s)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    config = load_gateway(args.config)
    paths = load_paths(config.paths_config)
    app = create_app(config, paths, load_contracts(config.contracts), MatrixBridge(paths.bridge_tmp))
    original = app.router.lifespan_context

    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def checked_lifespan(app):
        async with original(app):
            assert not any(name == prefix or name.startswith(prefix + ".") for name in sys.modules
                           for prefix in ("ddagent.eval", "ddagent.data.gold"))
            (paths.bridge_tmp.parent / "imports.json").write_text(
                json.dumps(sorted(sys.modules)), encoding="utf-8", newline="\n")
            yield
    app.router.lifespan_context = checked_lifespan
    uvicorn.run(app, host=config.server.host, port=config.server.port, proxy_headers=False,
                access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
