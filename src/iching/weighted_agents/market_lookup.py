from __future__ import annotations

import json
import re
from typing import Any, Literal, cast

import httpx
import structlog

from src.iching.weighted_agents.models import MatchInput, MarketLookupResult

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
_LOOKUP_TIMEOUT = 10.0


class PolymarketMarketLookup:
    """Find matching Polymarket market for a match input and extract odds."""

    def __init__(self, timeout: float = _LOOKUP_TIMEOUT) -> None:
        self._timeout = timeout

    async def lookup(self, match: MatchInput) -> MarketLookupResult:
        query = f"{match.home_team} {match.away_team}"
        try:
            markets = await self._search_markets(query)
        except Exception as exc:
            logger.warning("market_lookup.search_failed", error=str(exc))
            return self._not_found()

        if not markets:
            return self._not_found()

        scored: list[tuple[float, dict[str, Any]]] = [
            (self._score_market_match(market, match), market) for market in markets
        ]
        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best_market = scored[0]

        if best_score < 0.3:
            logger.info("market_lookup.no_confident_match", best_score=best_score)
            return self._not_found()

        market_type = self._classify_market(best_market)
        home_odds, away_odds = self._extract_odds(best_market)

        if home_odds is None:
            return MarketLookupResult(
                market_id=self._safe_str(best_market.get("id")),
                market_question=self._safe_str(best_market.get("question")),
                market_type=market_type,
                home_odds=None,
                away_odds=None,
                odds_filter="PASS",
                warning="Could not parse odds from market",
            )

        odds_filter = self._apply_odds_filter(home_odds)
        warning = None
        if market_type == "three_way":
            warning = "Market nay co ket qua Hoa — day la keo 3 chieu. Ket qua co the kem chinh xac hon."
        elif odds_filter == "BLOCK":
            warning = f"Polymarket odds cho {match.home_team} chi {home_odds:.0%} — thi truong nghieng nguoc chieu."
        elif odds_filter == "CAUTION":
            warning = f"Polymarket odds cho {match.home_team} la {home_odds:.0%} — thi truong chua ro rang."

        return MarketLookupResult(
            market_id=self._safe_str(best_market.get("id")),
            market_question=self._safe_str(best_market.get("question")),
            market_type=market_type,
            home_odds=home_odds,
            away_odds=away_odds,
            odds_filter=odds_filter,
            warning=warning,
        )

    async def _search_markets(self, query: str) -> list[dict[str, Any]]:
        params = {
            "search": query,
            "active": "true",
            "closed": "false",
            "limit": "10",
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{GAMMA_BASE}/markets", params=params)
            response.raise_for_status()
            payload_obj: object = response.json()

        if not isinstance(payload_obj, list):
            return []

        payload_list = cast(list[object], payload_obj)
        markets: list[dict[str, Any]] = []
        for item_obj in payload_list:
            if isinstance(item_obj, dict):
                markets.append(cast(dict[str, Any], item_obj))
        return markets

    def _classify_market(self, market: dict[str, Any]) -> Literal["binary", "three_way", "unknown"]:
        try:
            outcomes_raw: object = market.get("outcomes")
            if not outcomes_raw:
                return "unknown"
            outcomes_obj: object = json.loads(outcomes_raw) if isinstance(outcomes_raw, str) else outcomes_raw
            if not isinstance(outcomes_obj, list):
                return "unknown"
            outcomes = cast(list[object], outcomes_obj)
            if len(outcomes) == 2:
                return "binary"
            if len(outcomes) >= 3:
                return "three_way"
            return "unknown"
        except (json.JSONDecodeError, TypeError):
            return "unknown"

    def _extract_odds(self, market: dict[str, Any]) -> tuple[float | None, float | None]:
        try:
            prices_raw: object = market.get("outcomePrices")
            if not prices_raw:
                return None, None
            prices_obj: object = json.loads(prices_raw) if isinstance(prices_raw, str) else prices_raw
            if not isinstance(prices_obj, list):
                return None, None
            prices = cast(list[object], prices_obj)
            if len(prices) < 2:
                return None, None
            first_text: str = str(prices[0])
            second_text: str = str(prices[1])
            return float(first_text), float(second_text)
        except (json.JSONDecodeError, TypeError, ValueError):
            return None, None

    def _score_market_match(self, market: dict[str, Any], match: MatchInput) -> float:
        question = str(market.get("question") or "").lower()
        if not question:
            return 0.0

        home_norm = self._normalize_team(match.home_team)
        away_norm = self._normalize_team(match.away_team)

        home_found = home_norm in question
        away_found = away_norm in question

        if home_found and away_found:
            return 1.0
        if home_found or away_found:
            return 0.5

        # Fallback: partial token overlap for multi-word team names.
        home_tokens = [t for t in re.split(r"[^a-z0-9]+", home_norm) if len(t) >= 3]
        away_tokens = [t for t in re.split(r"[^a-z0-9]+", away_norm) if len(t) >= 3]
        home_overlap = any(token in question for token in home_tokens)
        away_overlap = any(token in question for token in away_tokens)

        if home_overlap and away_overlap:
            return 0.7
        if home_overlap or away_overlap:
            return 0.25
        return 0.0

    @staticmethod
    def _normalize_team(team: str) -> str:
        return re.sub(r"\s+", " ", str(team or "").strip().lower())

    @staticmethod
    def _safe_str(value: object) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _apply_odds_filter(odds: float) -> Literal["PASS", "CAUTION", "BLOCK"]:
        if odds < 0.45:
            return "BLOCK"
        if odds < 0.55:
            return "CAUTION"
        return "PASS"

    @staticmethod
    def _not_found() -> MarketLookupResult:
        return MarketLookupResult(
            market_id=None,
            market_question=None,
            market_type="unknown",
            home_odds=None,
            away_odds=None,
            odds_filter="PASS",
            warning=None,
        )

