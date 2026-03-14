from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
import structlog

from src.events.schemas import MarketCandidateEvent

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
SPORTS_TAGS = {
    "soccer",
    "football",
    "basketball",
    "baseball",
    "hockey",
    "tennis",
    "mma",
    "boxing",
    "golf",
    "nba",
    "nfl",
    "nhl",
    "mlb",
    "cricket",
    "rugby",
}


class PolymarketAPIError(Exception):
    """Raised when Polymarket Gamma API returns non-success responses."""


class PolymarketClient:
    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{GAMMA_BASE}/markets")

        if response.status_code != 200:
            raise PolymarketAPIError(
                f"Gamma API returned {response.status_code}: {response.text[:200]}",
            )

        raw_markets = response.json()
        if not isinstance(raw_markets, list):
            raise PolymarketAPIError("Gamma API returned invalid payload (expected list).")

        parsed: list[MarketCandidateEvent] = []
        for market in raw_markets:
            if not isinstance(market, dict):
                logger.warning("ingestion.skip_market_invalid_payload", payload=market)
                continue

            tags = self._extract_tags(market.get("tags", []))
            if not tags.intersection(SPORTS_TAGS):
                continue

            try:
                parsed.append(self._parse_market(market, tags))
            except (TypeError, ValueError, KeyError) as exc:
                logger.warning(
                    "ingestion.skip_market_parse_error",
                    market_id=market.get("id"),
                    error=str(exc),
                )

        logger.info("ingestion.fetched_sports_markets", count=len(parsed))
        return parsed

    def _parse_market(self, market: dict[str, Any], tags: set[str]) -> MarketCandidateEvent:
        token_ids = market["clobTokenIds"]
        if not isinstance(token_ids, list) or len(token_ids) < 2:
            raise ValueError("Invalid clobTokenIds.")

        best_bid = float(market.get("bestBid", 0.0))
        best_ask = float(market.get("bestAsk", 0.0))
        implied_prob_yes = (best_bid + best_ask) / 2.0

        resolve_time_raw = str(market["endDate"]).replace("Z", "+00:00")
        resolve_time = datetime.fromisoformat(resolve_time_raw)

        sport = next((tag for tag in tags if tag in SPORTS_TAGS), "unknown")

        return MarketCandidateEvent(
            market_id=str(market["id"]),
            condition_id=str(market["conditionId"]),
            token_yes=str(token_ids[0]),
            token_no=str(token_ids[1]),
            sport=sport,
            spread=float(market.get("spread", 0.0)),
            liquidity=float(market.get("liquidity", 0.0)),
            volume=float(market.get("volume24hr", 0.0)),
            resolve_time=resolve_time,
            implied_prob_yes=implied_prob_yes,
        )

    @staticmethod
    def _extract_tags(raw_tags: Any) -> set[str]:
        if not isinstance(raw_tags, list):
            return set()

        tags: set[str] = set()
        for tag in raw_tags:
            if isinstance(tag, dict):
                tag_id = str(tag.get("id", "")).strip().lower()
                tag_slug = str(tag.get("slug", "")).strip().lower()
                tag_label = str(tag.get("label", "")).strip().lower()
                if tag_id:
                    tags.add(tag_id)
                if tag_slug:
                    tags.add(tag_slug)
                if tag_label:
                    tags.add(tag_label)
            elif isinstance(tag, str):
                cleaned = tag.strip().lower()
                if cleaned:
                    tags.add(cleaned)
        return tags

