"""Startup-only synthetic model load, outside SessionStore and perception cache."""

import logging
import os
import shutil
import tempfile
import time
from pathlib import Path

import anyio

from ddagent.dora_bridge.paths import unaliased_child
from ddagent.ledger import store as disk
from ddagent.raster.inspect import inspect_raster

LOG = logging.getLogger(__name__)


def _cleanup(directory: Path) -> None:
    # Walk without following links/junctions. Validate before deleting any item.
    entries = []
    def walk(root):
        for entry in sorted(root.iterdir()):
            entry = disk.child(root, entry.name)
            if entry.is_dir():
                walk(entry)
            entries.append(entry)
    directory = disk.child(directory.parent, directory.name)
    walk(directory)
    for entry in entries:
        entry.rmdir() if entry.is_dir() else entry.unlink()
    directory.rmdir()


async def warmup(bridge, fixture_root: Path, timeout_s: float) -> dict:
    started = time.monotonic()
    status = {"status": "running", "synthetic": True, "tool": "seg.building_damage"}
    try:
        async with bridge.locked():
            pointer = unaliased_child(bridge.temp_root, ".session")
            previous = pointer.read_bytes() if pointer.exists() else None
            pointer_stat = pointer.stat() if previous is not None else None
            directory = Path(tempfile.mkdtemp(prefix="warmup-", dir=bridge.temp_root))
            try:
                inputs = disk.child(directory, "inputs")
                inputs.mkdir()
                for name in ("pre_opt.tif", "post_opt.tif"):
                    source = disk.child(fixture_root, name)
                    shutil.copyfile(source, disk.child(inputs, name))
                async with bridge.service("seg.building_damage"):
                    result = await bridge.call("seg.building_damage", {
                        "pre_image_path": str(inputs / "pre_opt.tif"),
                        "post_image_path": str(inputs / "post_opt.tif")}, directory.name, timeout_s)
                raw = result.parsed
                if (result.transport_error or not isinstance(raw, dict) or "error" in raw
                        or raw.get("status") == "stub" or not isinstance(raw.get("mask_path"), str)):
                    raise ValueError("warmup perception failed")
                output = Path(raw["mask_path"])
                if output.parent != directory:
                    raise ValueError("warmup output escaped owned directory")
                header = await anyio.to_thread.run_sync(inspect_raster, disk.child(directory, output.name))
                if header.width != 64 or header.height != 64:
                    raise ValueError("warmup output differs from synthetic input")
                status["status"] = "succeeded"
            finally:
                with anyio.CancelScope(shield=True):
                    try:
                        if previous is not None:
                            # .session is an internal fixed filename, outside
                            # safe_leaf's public identifier language. Validate
                            # it with unaliased_child and publish closed bytes.
                            with tempfile.NamedTemporaryFile(dir=bridge.temp_root, prefix="warmup-pointer-",
                                                             delete=False) as stream:
                                temporary = Path(stream.name)
                                try:
                                    stream.write(previous)
                                    stream.flush()
                                    os.fsync(stream.fileno())
                                except BaseException:
                                    stream.close()
                                    temporary.unlink(missing_ok=True)
                                    raise
                            try:
                                pointer = unaliased_child(bridge.temp_root, ".session")
                                disk.replace(temporary, pointer)
                            finally:
                                temporary.unlink(missing_ok=True)
                            os.utime(pointer, ns=(pointer_stat.st_atime_ns, pointer_stat.st_mtime_ns))
                        elif pointer.exists():
                            if pointer.read_bytes() != directory.name.encode("utf-8"):
                                raise ValueError("warmup refuses to remove an unrelated session pointer")
                            pointer.unlink()
                    finally:
                        await anyio.to_thread.run_sync(_cleanup, directory)
    except BaseException as exc:
        status["status"] = "failed" if isinstance(exc, Exception) else "cancelled"
        status["error_type"] = type(exc).__name__
        if not isinstance(exc, Exception):
            raise
    finally:
        status["duration_s"] = time.monotonic() - started
        LOG.info("startup warmup %s", status)
    return status
