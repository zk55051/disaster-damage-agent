"""Load validated contracts and resolve either DORA dotted names or aliases."""

from pathlib import Path

from ddagent.schemas.tool_contracts import (
    INPUT_KINDS,
    Category,
    ContractsDocument,
    EmptyNote,
    OutputSpec,
    ParamKind,
    ToolContract,
)


class Contracts(ContractsDocument):
    @property
    def alias_to_dotted(self) -> dict[str, str]:
        return {tool.alias: name for name, tool in self.tools.items()}

    @property
    def dotted_to_alias(self) -> dict[str, str]:
        return {name: tool.alias for name, tool in self.tools.items()}

    def _tool(self, tool: str) -> ToolContract:
        name = tool if tool in self.tools else self.alias_to_dotted.get(tool, tool)
        return self.tools[name]

    def param_kind(self, tool: str, param: str) -> ParamKind | None:
        return self._tool(tool).params[param].kind

    def path_params(self, tool: str) -> list[str]:
        contract = self._tool(tool)
        return [name for name in contract.param_order if contract.params[name].kind in INPUT_KINDS]

    def outputs(self, tool: str) -> dict[str, OutputSpec]:
        return dict(self._tool(tool).outputs)

    def category(self, tool: str) -> Category:
        return self._tool(tool).category

    def empty_notes(self, tool: str) -> list[EmptyNote]:
        return [*self._tool(tool).empty_notes, *self.global_empty_notes]

    def is_cacheable(self, tool: str) -> bool:
        return self._tool(tool).cacheable


def load_contracts(path: str | Path) -> Contracts:
    """Reject malformed, inconsistent or hash-mismatched documents on load."""
    return Contracts.model_validate_json(Path(path).read_text(encoding="utf-8"))
