"""Risk seviyeleri ve sıralaması."""

from typing import Literal

RiskLevel = Literal["low", "medium", "high", "critical"]
LEVELS: tuple[RiskLevel, ...] = ("low", "medium", "high", "critical")


def rank(level: RiskLevel) -> int:
    return LEVELS.index(level)


def highest(*levels: RiskLevel) -> RiskLevel:
    return max(levels, key=rank)


def at_least(level: RiskLevel, minimum: RiskLevel) -> bool:
    return rank(level) >= rank(minimum)
