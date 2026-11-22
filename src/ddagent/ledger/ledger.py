"""Evidence lineage over the session's registry, ready for P6 and A2."""

from ddagent.ledger.handles import HandleRegistry
from ddagent.schemas.ledger import Artifact
from ddagent.schemas.session import InputRecord


class Ledger:
    def __init__(self, registry: HandleRegistry) -> None:
        self.registry = registry

    def upstream(self, handle: str) -> list[InputRecord | Artifact]:
        result, seen, active = [], set(), set()

        def visit(current: str):
            if current in active:
                raise ValueError("ledger cycle")
            record = self.registry.get(current)
            if current in seen:
                return
            active.add(current)
            if isinstance(record, Artifact):
                for edge in sorted(record.inputs, key=lambda e: (e.param, e.handle)):
                    visit(edge.handle)
            active.remove(current)
            seen.add(current)
            if current != handle:
                result.append(record)

        visit(handle)
        return result

    def register(self, artifacts: list[Artifact]) -> None:
        for artifact in artifacts:
            for edge in artifact.inputs:
                if edge.handle == artifact.handle:
                    raise ValueError("ledger cycle")
                record = self.registry.get(edge.handle)
                if record.sha256 != edge.sha256:
                    raise ValueError("input receipt SHA mismatch")
                self.upstream(edge.handle)
        self.registry.register(artifacts)
