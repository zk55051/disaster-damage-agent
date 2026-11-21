"""Synthetic stdio MCP fixture; stdout is exclusively SDK protocol output.

API verified against installed mcp 1.27.0: server.fastmcp.server.FastMCP
constructor/tool/run and client.stdio.stdio_client. No DORA imports or GPU.
"""

import argparse
import math
import os
from pathlib import Path

import anyio
from mcp.server.fastmcp import FastMCP

from ddagent.dora_bridge.paths import safe_leaf, session_directory, unaliased_child

CONTENT = b"synthetic MCP fixture\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp_dir", required=True)
    parser.add_argument("--bridge-tools", action="store_true")
    parser.add_argument("--no-initialize", action="store_true")
    parser.add_argument("--ignore-eof", action="store_true")
    args = parser.parse_args()
    root = Path(args.temp_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    server = FastMCP("synthetic-dora", log_level="WARNING")

    def output_directory() -> Path:
        session_file = root / ".session"
        session = session_file.read_text(encoding="utf-8").strip() if session_file.is_file() else ""
        directory = session_directory(root, session) if session else root
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @server.tool()
    def echo_write(filename: str = "echo.txt") -> dict:
        safe_leaf(filename)
        path = unaliased_child(output_directory(), filename)
        path.write_bytes(CONTENT)
        return {"path": str(path), "pid": os.getpid()}

    @server.tool()
    async def sleep(seconds: float) -> dict:
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("seconds must be finite and nonnegative")
        await anyio.sleep(seconds)
        return {"slept": seconds, "pid": os.getpid()}

    @server.tool()
    def crash() -> dict:
        os._exit(23)

    if args.bridge_tools:
        @server.tool(name="calc.div")
        async def divide(a: float, b: float) -> dict:
            if a == -1:
                await anyio.sleep(b)
            if a == -2:
                os._exit(24)
            return {"tool": "calc.div", "ratio": a / b if b else 0, "pid": os.getpid()}

        @server.tool(name="seg.building_damage")
        def segment(pre_image_path: str, post_image_path: str) -> dict:
            return echo_write()

        @server.tool(name="seg.building_damage_opt_sar")
        def segment_sar(pre_image_path: str, post_image_path: str) -> dict:
            return echo_write()

        @server.tool(name="ras.area", structured_output=False)
        def raw(mask_path: str, classes: list[int] | None = None, pixel_size_m: float = 1) -> str:
            return "deliberately not JSON"

    if args.no_initialize:
        import time
        time.sleep(60)
        return

    server.run(transport="stdio")
    if args.ignore_eof:
        import time
        time.sleep(60)


if __name__ == "__main__":
    main()
