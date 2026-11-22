"""Structural input/output roles; unknown and ambiguous paths never match."""

from dataclasses import dataclass, field

from ddagent.eval.steps import Step


def basename(value: str) -> str:
    return value.replace("\\", "/").rsplit("/", 1)[-1]


@dataclass
class PathRoles:
    inputs: dict[str, tuple[tuple, str]]  # handle -> (keypath, dataset rel_path)
    gold: list
    predicted: list[Step]
    align: dict[int, int]  # gold index -> predicted *step_idx*, not sequence position
    absolute_inputs: dict[str, str] = field(default_factory=dict)

    def input_role(self, value: str, *, full_only=False) -> tuple | None:
        if value in self.inputs:
            return ("in", self.inputs[value][0])
        matches = {key for h, (key, path) in self.inputs.items()
                   if value == path or value == self.absolute_inputs.get(h)}
        if matches:
            return ("in", next(iter(matches))) if len(matches) == 1 else ("unknown", value)
        if full_only:
            return None
        matches = {key for key, path in self.inputs.values() if basename(path) == basename(value)}
        if matches:
            return ("in", next(iter(matches))) if len(matches) == 1 else ("unknown", value)
        return None

    def gold_role(self, value: str, current: int) -> tuple:
        role = self.input_role(value)
        if role is not None:
            return role
        from ddagent.pipelines.rgold import walk

        matches = {(i, ".".join(map(str, path))) for i, step in enumerate(self.gold[:current])
                   for path, child in walk(step.obs) if path and child == value}
        return ("out", *next(iter(matches))) if len(matches) == 1 else ("unknown", value)

    def pred_role(self, value: str, current: int) -> tuple:
        role = self.input_role(value, full_only=True)
        if role is not None:
            return role
        sources = {(s.idx, key) for s in self.predicted if s.idx < current and s.status == "SUCCEEDED"
                   for key, path in s.outputs.items() if value in {path, f"@s{s.idx}.{key}"}}
        if len(sources) == 1:
            producer, key = next(iter(sources))
            inverse = {p: g for g, p in self.align.items()}
            return ("out", inverse.get(producer), key)
        if sources:
            return ("unknown", value)
        return self.input_role(value) or ("unknown", value)


def roles_equal(gold: tuple, predicted: tuple) -> bool:
    return gold[0] != "unknown" and predicted[0] != "unknown" and None not in predicted and gold == predicted
