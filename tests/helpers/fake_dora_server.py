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

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
