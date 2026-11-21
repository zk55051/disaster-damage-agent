"""Synthetic stdio MCP fixture; stdout is exclusively SDK protocol output.

API verified against installed mcp 1.27.0: server.fastmcp.server.FastMCP
constructor/tool/run and client.stdio.stdio_client. No DORA imports or GPU.
"""

import argparse
import math
import os
import re
from pathlib import Path

import anyio
from mcp.server.fastmcp import FastMCP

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
        if session and (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", session) or session.endswith(".")):
            raise ValueError("unsafe session directory")
        directory = root / session
        if directory.is_symlink() or not directory.resolve().is_relative_to(root):
            raise ValueError("session directory escapes temp root")
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @server.tool()
    def echo_write(filename: str = "echo.txt") -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", filename) or filename.endswith("."):
            raise ValueError("filename must be one safe leaf")
        path = output_directory() / filename
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("output path escapes temp root")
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
