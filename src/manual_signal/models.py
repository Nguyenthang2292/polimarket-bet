from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


@dataclass(slots=True)
class MatchInput:
    raw: str
    home_team: str
    away_team: str
    league: str
    slug: str


@dataclass(slots=True)
class SourceResult:
    source: str
    weight: float
    predicted_winner: str | None
    reasoning: str
    confidence: float
    error: str | None = None


@dataclass(slots=True)
class WinnerPrediction:
    recommended_team: str
    weighted_score: float
    sources: list[SourceResult]
    sources_agreement: str
    polymarket_odds: float | None = None
    polymarket_odds_filter: Literal["PASS", "CAUTION", "BLOCK"] | None = None
    polymarket_market_type: Literal["binary", "three_way", "unknown"] | None = None
    polymarket_warning: str | None = None


@dataclass(slots=True)
class ManualSizingAdvice:
    balance_usdc: float
    base_stake: float
    martingale_strategy: str
    martingale_stake: float
    martingale_step: int
    strategy_rationale: str
    risk_warning: str | None = None


@dataclass(slots=True)
class MarketLookupResult:
    market_id: str | None
    market_question: str | None
    market_type: Literal["binary", "three_way", "unknown"]
    home_odds: float | None
    away_odds: float | None
    odds_filter: Literal["PASS", "CAUTION", "BLOCK"]
    warning: str | None


@dataclass(slots=True)
class LiveBetCandidate:
    market_id: str
    question: str
    home_team: str
    away_team: str
    sport: str
    home_odds: float
    away_odds: float
    leading_team: str
    leading_odds: float
    elapsed_pct: float
    liquidity: float


@dataclass(slots=True)
class ManualSignalReport:
    match_input: MatchInput
    winner_prediction: WinnerPrediction
    iching_verdict: str
    iching_interpretation: str
    sizing_advice: ManualSizingAdvice
    generated_at: datetime
    errors: list[str] = field(default_factory=list)
    market_lookup: MarketLookupResult | None = None
