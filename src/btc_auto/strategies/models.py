from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

StrategyName = Literal[
    "arb",
    "pair_accumulator",
    "dca",
    "copy_trade",
    "smart_ape",
    "primary_probability",
    "momentum",
]


@dataclass(slots=True)
class StrategyDecision:
    strategy: StrategyName
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    outcome: Literal["YES", "NO"] | None
    token_id: str | None
    price: float
    amount_usdc: float
    score: int
    confidence: float
    priority: int
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class StrategyState:
    strategy: StrategyName
    market_id: str
    active: bool = False
    data: dict[str, Any] = field(default_factory=dict)
