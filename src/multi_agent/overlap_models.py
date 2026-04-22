from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


@dataclass(slots=True, frozen=True)
class MarketCandidate:
    market_id: str
    source_agent: str
    base_score: float
    yes_price: float | None
    tags: frozenset[str] = field(default_factory=frozenset)
    discovered_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class FocusMarket:
    market_id: str
    aggregate_score: float
    contributing_agents: frozenset[str]
    domain_pool: str
    selected_at: datetime


@dataclass(slots=True, frozen=True)
class AgentMarketCoverage:
    market_id: str
    agent_name: str
    evaluated_at: datetime
    verdict: Literal["SIGNAL", "SKIP", "ERROR"]
