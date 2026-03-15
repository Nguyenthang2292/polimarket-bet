from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
import structlog

from src.events.schemas import MarketCandidateEvent

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
SPORTS_ENDPOINT = f"{GAMMA_BASE}/sports"
MARKETS_ENDPOINT = f"{GAMMA_BASE}/markets"
MARKETS_QUERY_PARAMS = {
    "active": "true",
    "closed": "false",
}
MARKETS_PAGE_LIMIT = 500


class PolymarketAPIError(Exception):
    """Raised when Polymarket Gamma API returns non-success responses."""


class PolymarketClient:
    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            sports_tags_by_id = await self._fetch_sports_tags_by_id(client)
            raw_markets = await self._fetch_markets(client)

        parsed: list[MarketCandidateEvent] = []
        for market in raw_markets:
            if not isinstance(market, dict):
                logger.warning("ingestion.skip_market_invalid_payload", payload=market)
                continue

            tag_ids = self._extract_tag_ids(market.get("tags", []))
            if not tag_ids.intersection(set(sports_tags_by_id.keys())):
                continue

            try:
                parsed.append(self._parse_market(market, tag_ids, sports_tags_by_id))
            except (TypeError, ValueError, KeyError) as exc:
                logger.warning(
                    "ingestion.skip_market_parse_error",
                    market_id=market.get("id"),
                    error=str(exc),
                )

        logger.info("ingestion.fetched_sports_markets", count=len(parsed))
        return parsed

    async def _fetch_sports_tags_by_id(self, client: httpx.AsyncClient) -> dict[str, str]:
        try:
            response = await client.get(SPORTS_ENDPOINT)
        except httpx.HTTPError as exc:
            raise PolymarketAPIError(f"Gamma /sports request failed: {exc}") from exc

        if response.status_code != 200:
            raise PolymarketAPIError(
                f"Gamma /sports returned {response.status_code}: {response.text[:200]}",
            )

        payload = response.json()
        if not isinstance(payload, list):
            raise PolymarketAPIError("Gamma /sports returned invalid payload (expected list).")

        sports_tags_by_id: dict[str, str] = {}
        for item in payload:
            if not isinstance(item, dict):
                continue

            raw_id = item.get("id", item.get("tag_id"))
            if raw_id is None:
                continue

            tag_id = str(raw_id).strip().lower()
            if not tag_id:
                continue

            sport_name = (
                str(item.get("slug") or item.get("name") or item.get("label") or "unknown")
                .strip()
                .lower()
            )
            sports_tags_by_id[tag_id] = sport_name

        if not sports_tags_by_id:
            raise PolymarketAPIError("Gamma /sports returned no usable sport tag IDs.")

        return sports_tags_by_id

    async def _fetch_markets(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        markets: list[dict[str, Any]] = []
        offset = 0

        while True:
            params = {
                **MARKETS_QUERY_PARAMS,
                "limit": str(MARKETS_PAGE_LIMIT),
                "offset": str(offset),
            }

            try:
                response = await client.get(MARKETS_ENDPOINT, params=params)
            except httpx.HTTPError as exc:
                raise PolymarketAPIError(f"Gamma /markets request failed: {exc}") from exc

            if response.status_code != 200:
                raise PolymarketAPIError(
                    f"Gamma /markets returned {response.status_code}: {response.text[:200]}",
                )

            payload = response.json()
            if not isinstance(payload, list):
                raise PolymarketAPIError("Gamma /markets returned invalid payload (expected list).")

            if not payload:
                break

            markets.extend(payload)

            if len(payload) < MARKETS_PAGE_LIMIT:
                break

            offset += MARKETS_PAGE_LIMIT

        return markets

    def _parse_market(
        self,
        market: dict[str, Any],
        tag_ids: set[str],
        sports_tags_by_id: dict[str, str],
    ) -> MarketCandidateEvent:
        token_ids = market["clobTokenIds"]
        if not isinstance(token_ids, list) or len(token_ids) < 2:
            raise ValueError("Invalid clobTokenIds.")

        best_bid_raw = market.get("bestBid")
        best_ask_raw = market.get("bestAsk")
        if best_bid_raw is None or best_ask_raw is None:
            raise ValueError("Missing bestBid/bestAsk.")

        best_bid = float(best_bid_raw)
        best_ask = float(best_ask_raw)
        if not (0.0 <= best_bid <= 1.0 and 0.0 <= best_ask <= 1.0):
            raise ValueError("Invalid bestBid/bestAsk range.")

        implied_prob_yes = (best_bid + best_ask) / 2.0
        if not (0.0 <= implied_prob_yes <= 1.0):
            raise ValueError("Invalid implied probability range.")

        resolve_time_raw = str(market["endDate"]).replace("Z", "+00:00")
        resolve_time = datetime.fromisoformat(resolve_time_raw)

        sport = next((sports_tags_by_id[tag_id] for tag_id in tag_ids if tag_id in sports_tags_by_id), "unknown")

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
    def _extract_tag_ids(raw_tags: Any) -> set[str]:
        if not isinstance(raw_tags, list):
            return set()

        tag_ids: set[str] = set()
        for tag in raw_tags:
            if isinstance(tag, dict):
                raw_id = tag.get("id", tag.get("tag_id"))
                if raw_id is not None:
                    cleaned_id = str(raw_id).strip().lower()
                    if cleaned_id:
                        tag_ids.add(cleaned_id)
            elif isinstance(tag, str):
                cleaned = tag.strip().lower()
                if cleaned:
                    tag_ids.add(cleaned)
        return tag_ids

