from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import re
from typing import Any

import structlog

from src.events.schemas import MarketCandidateEvent
from src.ingestion.polymarket_client import PolymarketClient
from src.manual_signal.live_state import LiveStateVerifier
from src.manual_signal.models import LiveBetCandidate

logger = structlog.get_logger()

_DRAW_KEYWORDS = frozenset({"draw", "tie", "hoa", "nem draw"})
_NON_MATCH_WINNER_KEYWORDS = frozenset(
    {
        "handicap",
        "spread",
        "over/under",
        "total points",
        "total goals",
        "total rounds",
        "total kills",
        "correct score",
        "exact score",
        "first half",
        "second half",
        "first quarter",
        "second quarter",
        "third quarter",
        "fourth quarter",
        "first period",
        "second period",
        "third period",
        "map ",
        "round ",
        "pistol round",
        "first blood",
        "race to",
        "corners",
        "yellow cards",
        "red cards",
        "to score",
        "double chance",
        "draw no bet",
        "winning margin",
        "win by",
    }
)

# Typical event durations in hours, keyed by Polymarket sport slug.
# Used as fallback when gameStartTime is absent from the API response.
_SPORT_DURATION_HOURS: dict[str, float] = {
    "nfl":          3.5,
    "ncaaf":        3.5,
    "mlb":          3.0,
    "combat":       3.0,   # UFC / MMA / boxing
    "cricket":      4.0,   # T20 format
    "formula1":     2.0,
    "nba":          2.5,
    "ncaab":        2.5,
    "nhl":          2.5,
    "tennis":       2.5,
    "soccer":       2.0,
    "wnba":         2.0,
    "esports":      1.5,
    "esport":       1.5,
    "golf":         5.0,
    "horse-racing": 0.5,
}
_DEFAULT_DURATION_HOURS: float = 2.5
_LIVE_WINDOW_MULTIPLIER: float = 4.0


@dataclass(slots=True)
class LiveScanDiagnostics:
    fetched: int = 0
    binary: int = 0
    elapsed_pass: int = 0
    too_late: int = 0       # elapsed >= max_elapsed_pct (game already over)
    too_certain: int = 0    # leading_odds >= 0.99 (outcome already settled)
    too_high_momentum: int = 0  # leading_odds > max_momentum
    momentum_pass: int = 0
    no_matchup: int = 0     # not a head-to-head market (e.g. "Will X win the title?")
    non_match_winner: int = 0  # head-to-head but not "match winner" market (map handicap, totals, props...)
    external_checked: int = 0
    external_live: int = 0
    external_not_live: int = 0
    external_unverified: int = 0
    external_provider: str | None = None
    external_source_by_market: dict[str, str] = field(default_factory=dict)
    external_error: str | None = None
    returned: int = 0
    min_elapsed_pct: float = 0.60
    max_elapsed_pct: float = 0.99
    min_momentum: float = 0.60
    max_momentum: float = 0.99
    fetch_error: str | None = None


class LiveBetScanner:
    """Scan Polymarket markets for live binary opportunities."""

    def __init__(
        self,
        polymarket_client: PolymarketClient,
        live_state_verifier: LiveStateVerifier | None = None,
        require_external_verification: bool = False,
    ) -> None:
        self._client = polymarket_client
        self._live_state_verifier = live_state_verifier
        self._require_external_verification = require_external_verification

    async def scan(
        self,
        min_elapsed_pct: float = 0.60,
        max_elapsed_pct: float = 0.99,
        min_momentum: float = 0.60,
        max_momentum: float = 0.99,
        max_results: int = 10,
    ) -> list[LiveBetCandidate]:
        results, _diagnostics = await self.scan_with_diagnostics(
            min_elapsed_pct=min_elapsed_pct,
            max_elapsed_pct=max_elapsed_pct,
            min_momentum=min_momentum,
            max_momentum=max_momentum,
            max_results=max_results,
        )
        return results

    async def scan_with_diagnostics(
        self,
        min_elapsed_pct: float = 0.60,
        max_elapsed_pct: float = 0.99,
        min_momentum: float = 0.60,
        max_momentum: float = 0.99,
        max_results: int = 10,
    ) -> tuple[list[LiveBetCandidate], dict[str, Any]]:
        diagnostics = LiveScanDiagnostics(
            min_elapsed_pct=min_elapsed_pct,
            max_elapsed_pct=max_elapsed_pct,
            min_momentum=min_momentum,
            max_momentum=max_momentum,
        )
        try:
            markets = await self._client.fetch_sports_markets()
        except Exception as exc:
            diagnostics.fetch_error = f"{type(exc).__name__}: {exc}"
            logger.warning("live_scanner.fetch_failed", error=diagnostics.fetch_error)
            return [], asdict(diagnostics)

        diagnostics.fetched = len(markets)
        candidates: list[LiveBetCandidate] = []
        for market in markets:
            if not self._is_binary_market(market):
                continue
            diagnostics.binary += 1

            elapsed = self._calculate_elapsed_pct(market)
            if elapsed < min_elapsed_pct:
                continue
            if elapsed >= max_elapsed_pct:
                # Game already ended; Polymarket hasn't closed it yet
                diagnostics.too_late += 1
                continue
            diagnostics.elapsed_pass += 1

            home_odds, away_odds = self._extract_odds(market)
            if home_odds is None or away_odds is None:
                continue

            leading_odds = max(home_odds, away_odds)
            if leading_odds < min_momentum:
                continue
            if leading_odds >= 0.99:
                # Outcome effectively settled (clinched title, 4-0 series, etc.)
                diagnostics.too_certain += 1
                continue
            if leading_odds > max_momentum:
                diagnostics.too_high_momentum += 1
                continue
            diagnostics.momentum_pass += 1

            home_team, away_team = self._parse_teams(market)
            if home_team in ("YES", "NO") or away_team in ("YES", "NO"):
                # Single-entity prediction market ("Will X win the Finals?") — not a head-to-head
                diagnostics.no_matchup += 1
                continue

            if not self._is_match_winner_market(market):
                diagnostics.non_match_winner += 1
                continue

            leading_team = home_team if home_odds >= away_odds else away_team

            candidates.append(
                LiveBetCandidate(
                    market_id=market.market_id,
                    question=str(market.market_question or market.market_title or market.market_id),
                    home_team=home_team,
                    away_team=away_team,
                    sport=market.sport,
                    home_odds=home_odds,
                    away_odds=away_odds,
                    leading_team=leading_team,
                    leading_odds=leading_odds,
                    elapsed_pct=elapsed,
                    liquidity=float(market.liquidity),
                )
            )

        if self._require_external_verification and self._live_state_verifier is None:
            diagnostics.external_error = "true live verification is not configured (missing sports feed credentials)"
            logger.warning(
                "live_scanner.external_live_state_missing",
                error=diagnostics.external_error,
            )
            return [], asdict(diagnostics)

        if self._live_state_verifier is not None and candidates:
            diagnostics.external_provider = self._live_state_verifier.provider_name
            diagnostics.external_checked = len(candidates)
            try:
                live_map = await self._live_state_verifier.filter_live_candidates(candidates)
            except Exception as exc:
                diagnostics.external_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "live_scanner.external_live_state_failed",
                    provider=diagnostics.external_provider,
                    error=diagnostics.external_error,
                )
                return [], asdict(diagnostics)

            if hasattr(self._live_state_verifier, "get_last_verification_sources"):
                try:
                    source_map = self._live_state_verifier.get_last_verification_sources()
                    if isinstance(source_map, dict):
                        diagnostics.external_source_by_market = {
                            str(market_id): str(source)
                            for market_id, source in source_map.items()
                            if market_id and source
                        }
                except Exception:
                    diagnostics.external_source_by_market = {}

            verified_candidates: list[LiveBetCandidate] = []
            for candidate in candidates:
                verdict = live_map.get(candidate.market_id)
                if verdict is True:
                    diagnostics.external_live += 1
                    verified_candidates.append(candidate)
                elif verdict is False:
                    diagnostics.external_not_live += 1
                else:
                    diagnostics.external_unverified += 1

            candidates = verified_candidates

        candidates.sort(key=lambda c: c.leading_odds, reverse=True)
        limited = candidates[:max_results]
        diagnostics.returned = len(limited)

        logger.info(
            "live_scanner.scan_completed",
            fetched=diagnostics.fetched,
            binary=diagnostics.binary,
            elapsed_pass=diagnostics.elapsed_pass,
            too_late=diagnostics.too_late,
            too_certain=diagnostics.too_certain,
            too_high_momentum=diagnostics.too_high_momentum,
            momentum_pass=diagnostics.momentum_pass,
            no_matchup=diagnostics.no_matchup,
            non_match_winner=diagnostics.non_match_winner,
            external_checked=diagnostics.external_checked,
            external_live=diagnostics.external_live,
            external_not_live=diagnostics.external_not_live,
            external_unverified=diagnostics.external_unverified,
            external_provider=diagnostics.external_provider,
            external_error=diagnostics.external_error,
            returned=diagnostics.returned,
            min_elapsed_pct=min_elapsed_pct,
            max_elapsed_pct=max_elapsed_pct,
            min_momentum=min_momentum,
            max_momentum=max_momentum,
            max_results=max_results,
        )

        return limited, asdict(diagnostics)

    def _is_binary_market(self, market: MarketCandidateEvent) -> bool:
        outcomes = getattr(market, "outcomes", None)
        if isinstance(outcomes, list) and len(outcomes) != 2:
            return False

        question = str(market.market_question or market.market_title or "").lower()
        return not any(keyword in question for keyword in _DRAW_KEYWORDS)

    def _calculate_elapsed_pct(self, market: MarketCandidateEvent) -> float:
        now = datetime.now(timezone.utc)

        # Prefer gameStartTime (actual kick-off). Fall back to estimating start
        # from typical sport duration when the API doesn't provide the field.
        start_time = market.game_start_time or self._estimate_start_from_sport(market)
        end_time = self._effective_end_time(market, start_time)

        if start_time is None or end_time is None or end_time <= start_time:
            return 0.0

        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)

        total = (end_time - start_time).total_seconds()
        elapsed = (now - start_time).total_seconds()
        if total <= 0:
            return 0.0
        return max(0.0, min(1.0, elapsed / total))

    def _effective_end_time(
        self,
        market: MarketCandidateEvent,
        start_time: datetime | None,
    ) -> datetime | None:
        if start_time is None:
            return market.resolve_time

        resolve_time = market.resolve_time
        if resolve_time is None:
            return None

        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        if resolve_time.tzinfo is None:
            resolve_time = resolve_time.replace(tzinfo=timezone.utc)

        from datetime import timedelta

        max_live_window = timedelta(hours=self._max_live_window_hours(market))
        return min(resolve_time, start_time + max_live_window)

    def _max_live_window_hours(self, market: MarketCandidateEvent) -> float:
        typical_duration = _SPORT_DURATION_HOURS.get(market.sport.lower(), _DEFAULT_DURATION_HOURS)
        return typical_duration * _LIVE_WINDOW_MULTIPLIER

    def _estimate_start_from_sport(self, market: MarketCandidateEvent) -> datetime | None:
        """Estimate game start as resolve_time minus typical sport duration.

        Returns None only if resolve_time itself is missing (should never happen
        given the schema, but guards against future model changes).
        """
        end_time = market.resolve_time
        if end_time is None:
            return None

        duration_h = _SPORT_DURATION_HOURS.get(market.sport.lower(), _DEFAULT_DURATION_HOURS)
        from datetime import timedelta
        return end_time - timedelta(hours=duration_h)

    @staticmethod
    def _extract_odds(market: MarketCandidateEvent) -> tuple[float | None, float | None]:
        outcome_prices = getattr(market, "outcome_prices", None)
        if isinstance(outcome_prices, list) and len(outcome_prices) >= 2:
            try:
                return float(outcome_prices[0]), float(outcome_prices[1])
            except (TypeError, ValueError):
                return None, None

        try:
            home = float(market.implied_prob_yes)
        except (TypeError, ValueError):
            return None, None
        home = max(0.0, min(1.0, home))
        away = max(0.0, min(1.0, 1.0 - home))
        return home, away

    @staticmethod
    def _parse_teams(market: MarketCandidateEvent) -> tuple[str, str]:
        outcomes = getattr(market, "outcomes", None)
        if isinstance(outcomes, list) and len(outcomes) >= 2:
            return str(outcomes[0]), str(outcomes[1])

        question = str(market.market_question or market.market_title or "")
        if not question:
            return "YES", "NO"

        # Most specific pattern first: "Will X beat/defeat Y?"
        beat_match = re.search(r"(?i)\bwill\s+(.+?)\s+(?:beat|defeat)\s+(.+?)\?*$", question)
        if beat_match:
            home = beat_match.group(1).strip()
            away = beat_match.group(2).strip(" ?")
            if home and away:
                return home, away

        # Normalize before applying "vs" match:
        #   1. Strip leading "Category: " prefix  (e.g. "LoL:", "Game Handicap:", "MLB:")
        #   2. Strip leading "Will "
        #   3. Remove handicap notation  (+1.5) / (-2.5)
        normalized = re.sub(r"(?i)^[^:]{1,35}:\s*", "", question).strip() or question
        normalized = re.sub(r"(?i)^will\s+", "", normalized).strip()
        normalized = re.sub(r"\s*\([+-]?\d+\.?\d*\)", "", normalized).strip()

        vs_match = re.search(r"(?i)^(.+?)\s+vs\.?\s+(.+?)(?:\s*\?.*)?$", normalized)
        if vs_match:
            home = LiveBetScanner._strip_team_context(vs_match.group(1).strip(" ?"))
            away = LiveBetScanner._strip_team_context(vs_match.group(2).strip(" ?"))
            if home and away:
                return home, away

        return "YES", "NO"

    @staticmethod
    def _is_match_winner_market(market: MarketCandidateEvent) -> bool:
        question = str(market.market_question or market.market_title or "").strip().lower()
        if not question:
            return True

        for keyword in _NON_MATCH_WINNER_KEYWORDS:
            if keyword in question:
                return False
        return True

    @staticmethod
    def _strip_team_context(name: str) -> str:
        """Strip trailing series format and competition context from a team name.

        Examples::
            "Power Rangers (BO3) - PREMIER SERIES Group B" -> "Power Rangers"
            "Lost Puppies - Map 1 Winner"                  -> "Lost Puppies"
            "Anyone's Legend (BO3) - LPL Group Ascend"     -> "Anyone's Legend"
            "BNK FEARX"                                    -> "BNK FEARX"  (unchanged)
        """
        # "(BOx)" and everything after it (e.g. "(BO3) - PREMIER SERIES Group B")
        name = re.sub(r"(?i)\s*\(bo\d+\).*$", "", name).strip()
        # " - <competition context>" (space-hyphen-space then non-whitespace)
        name = re.sub(r"\s+-\s+\S.*$", "", name).strip()
        return name
