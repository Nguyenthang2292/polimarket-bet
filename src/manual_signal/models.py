from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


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
class ManualSignalReport:
    match_input: MatchInput
    winner_prediction: WinnerPrediction
    iching_verdict: str
    iching_interpretation: str
    sizing_advice: ManualSizingAdvice
    generated_at: datetime
    errors: list[str] = field(default_factory=list)
