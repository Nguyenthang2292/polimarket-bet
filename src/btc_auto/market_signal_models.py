from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal


@dataclass(slots=True)
class MarketSignal:
    source: str
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    confidence: float
    score: float
    weight: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MarketSignalFusionResult:
    direction: Literal["UP", "DOWN", "NEUTRAL"]
    score: float
    confidence: float
    signals: list[MarketSignal] = field(default_factory=list)
    up_contribution: float = 0.0
    down_contribution: float = 0.0
    total_contribution: float = 0.0
    actionable: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ProbabilitySample:
    market_id: str
    token_id: str
    timestamp: datetime
    yes_price: float
    no_price: float
