from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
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
    degraded: bool = False
    missing_sources: list[str] = field(default_factory=list)
    penalty_applied: float = 0.0
    fallback_used: bool = False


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
class TimeCheckResult:
    match_input: str
    found: bool
    period: str | None
    minutes_remaining: int | None
    match_confidence: float
    polymarket_confirmed: bool
    polymarket_market_id: str | None
    error: str | None = None
    elapsed_pct: float | None = None
    elapsed_pct_estimated: bool = False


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


def _slugify_match(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").lower()
    return text or datetime.now(timezone.utc).strftime("manual-signal-%Y%m%d%H%M%S")


def parse_match_input(raw_input: str) -> MatchInput:
    """Parse 'Team A vs Team B / League' string into a MatchInput.

    Raises ValueError with a user-friendly message when the format is invalid.
    """
    raw = str(raw_input or "").strip()
    if not raw:
        raise ValueError("Vui lòng nhập trận đấu theo định dạng: Team A vs Team B / League")

    if "/" not in raw:
        raise ValueError("Thieu league. Dinh dang dung: Team A vs Team B / League")

    teams_part, league_part = raw.split("/", maxsplit=1)
    league = league_part.strip()
    if not league:
        raise ValueError("League khong duoc de trong")

    split = re.split(r"\s+vs\.?\s+", teams_part.strip(), maxsplit=1, flags=re.IGNORECASE)
    if len(split) != 2:
        raise ValueError("Khong parse duoc doi bong. Dinh dang dung: Team A vs Team B / League")
    home_team = split[0].strip()
    away_team = split[1].strip()
    if not home_team or not away_team:
        raise ValueError("Ten doi bong khong hop le")

    slug = _slugify_match(f"{home_team} vs {away_team} {league}")
    return MatchInput(
        raw=raw,
        home_team=home_team,
        away_team=away_team,
        league=league,
        slug=slug,
    )


def _default_errors() -> list[str]:
    return []


@dataclass(slots=True)
class ManualSignalReport:
    match_input: MatchInput
    winner_prediction: WinnerPrediction
    iching_verdict: str
    iching_interpretation: str
    sizing_advice: ManualSizingAdvice
    generated_at: datetime
    errors: list[str] = field(default_factory=_default_errors)
    market_lookup: MarketLookupResult | None = None
