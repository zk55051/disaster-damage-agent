from typing import Annotated

from nonexistent_dora_dependency import _tool_guard, make_default, mcp

raise RuntimeError("AST ONLY: never execute this module")

@_tool_guard("fake.measure")
@mcp.tool(name="fake.measure", description="  Original description.\n第二行  ")
def measure(image_path: Annotated[str, "Path input"], classes: list[int] = None,
            scale: float = 0.3, options: dict = {"active": True}, factory=make_default()):  # noqa: B006, B008
    return image_path

@mcp.tool(name="fake.async", description="Async tool")
@_tool_guard("fake.async")
async def other(a: int, /, *items: str, flag: bool = False, required_kw: str, **extras):
    return a
