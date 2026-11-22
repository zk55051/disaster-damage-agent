"""Configuration-backed profiles; raw-path capability is process-local."""

from dataclasses import dataclass
from typing import Literal

from ddagent.config import GatewayConfig

PRE_CHECKS = frozenset(f"P{i}" for i in range(2, 9))
ALWAYS_ENFORCE = frozenset({"P1", "S0", "Q1", "Q2", "Q3", "Q4", "Q5"})


@dataclass(frozen=True)
class Profile:
    pre_enforce: frozenset[str]
    pre_shadow: frozenset[str]
    answer: Literal["enforce", "shadow", "off"]
    allow_raw_paths: bool = False

    def __post_init__(self) -> None:
        if self.pre_enforce & self.pre_shadow:
            raise ValueError("profile checks cannot be both enforce and shadow")
        if (self.pre_enforce | self.pre_shadow) - {"P1", "S0"} != PRE_CHECKS:
            raise ValueError("each P2–P8 check must be enforce or shadow")
        if self.pre_shadow & {"P1", "S0"}:
            raise ValueError("P1 and S0 are always enforce")

    def enforces(self, check: str) -> bool:
        return check in ALWAYS_ENFORCE or check in self.pre_enforce


def load_profile(config: GatewayConfig, name: str, *, internal_replay: bool = False) -> Profile:
    """HTTP/admin strings alone cannot grant internal evaluation capabilities."""
    if name not in {"base", "bind", "full", "replay"}:
        raise ValueError("unknown profile")
    item = getattr(config.profiles, name)
    return Profile(frozenset(item.pre_enforce) | {"P1", "S0"}, frozenset(item.pre_shadow), item.answer,
                   allow_raw_paths=bool(name == "replay" and internal_replay and item.allow_raw_paths))
