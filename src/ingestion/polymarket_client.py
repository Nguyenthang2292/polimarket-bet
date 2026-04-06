from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import re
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

_SPORT_ALIASES: dict[str, set[str]] = {
    "combat": {"ufc", "mma", "boxing", "fight night", "bellator"},
    "cricket": {"ipl", "t20", "odi"},
    "formula1": {"formula 1", "f1", "grand prix"},
    "golf": {"pga", "masters", "ryder cup"},
    "horse-racing": {"horse racing", "kentucky derby", "preakness", "belmont stakes"},
    "mlb": {"baseball", "world series"},
    "nba": {"basketball"},
    "ncaab": {"college basketball", "march madness"},
    "ncaaf": {"college football"},
    "nfl": {"super bowl"},
    "nhl": {"hockey", "stanley cup"},
    "soccer": {"fifa", "uefa", "premier league", "champions league", "la liga", "serie a", "bundesliga"},
    "tennis": {"atp", "wta", "wimbledon", "french open", "australian open", "us open"},
    "wnba": {"women's basketball"},
}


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
        parse_error_counts: dict[str, int] = {}
        for market in raw_markets:
            if not isinstance(market, dict):
                logger.warning("ingestion.skip_market_invalid_payload", payload=market)
                continue

            sport = self._resolve_market_sport(market, sports_tags_by_id)
            if sport is None:
                continue

            try:
                parsed.append(self._parse_market(market, sport))
            except (TypeError, ValueError, KeyError) as exc:
                parse_error_counts[str(exc)] = parse_error_counts.get(str(exc), 0) + 1

        if parse_error_counts:
            logger.warning("ingestion.skip_market_parse_summary", reasons=parse_error_counts)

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

            sport_name = self._normalize_sport_name(
                item.get("sport") or item.get("slug") or item.get("name") or item.get("label"),
            )
            if sport_name is None:
                continue

            tag_ids = set()
            tag_ids.update(self._coerce_tag_ids(item.get("id")))
            tag_ids.update(self._coerce_tag_ids(item.get("tag_id")))
            tag_ids.update(self._coerce_tag_ids(item.get("tags")))
            for tag_id in tag_ids:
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
        sport: str,
    ) -> MarketCandidateEvent:
        token_ids = self._parse_token_ids(market["clobTokenIds"])
        if len(token_ids) < 2:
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

        resolve_time_value = (
            market.get("endDate")
            or market.get("gameStartTime")
            or self._first_event_value(market, "endDate")
            or self._first_event_value(market, "gameStartTime")
        )
        if resolve_time_value is None:
            raise ValueError("Missing endDate/gameStartTime.")

        resolve_time_raw = str(resolve_time_value).replace("Z", "+00:00")
        resolve_time = datetime.fromisoformat(resolve_time_raw)

        market_question = self._optional_text(market.get("question"))
        market_title = self._optional_text(market.get("title") or market.get("groupItemTitle"))
        event_title = self._optional_text(self._first_event_value(market, "title"))

        game_start_time: datetime | None = None
        game_start_raw = (
            market.get("gameStartTime")
            or self._first_event_value(market, "gameStartTime")
            or self._first_event_value(market, "startDate")
            or market.get("startDate")
        )
        if game_start_raw is not None:
            try:
                game_start_time = datetime.fromisoformat(str(game_start_raw).replace("Z", "+00:00"))
            except ValueError:
                pass

        return MarketCandidateEvent(
            market_id=str(market["id"]),
            condition_id=str(market["conditionId"]),
            token_yes=str(token_ids[0]),
            token_no=str(token_ids[1]),
            sport=sport,
            market_question=market_question,
            market_title=market_title,
            event_title=event_title,
            spread=float(market.get("spread", 0.0)),
            liquidity=float(market.get("liquidity", 0.0)),
            volume=float(market.get("volume24hr", 0.0)),
            resolve_time=resolve_time,
            implied_prob_yes=implied_prob_yes,
            game_start_time=game_start_time,
        )

    def _resolve_market_sport(
        self,
        market: dict[str, Any],
        sports_tags_by_id: dict[str, str],
    ) -> str | None:
        tag_ids = self._extract_market_tag_ids(market)
        for tag_id in tag_ids:
            sport = sports_tags_by_id.get(tag_id)
            if sport is not None:
                return sport

        known_sports = set(sports_tags_by_id.values())
        direct_sport_candidates = [
            market.get("sport"),
            self._first_event_value(market, "sport"),
        ]
        for candidate in direct_sport_candidates:
            normalized = self._normalize_sport_name(candidate)
            if normalized is not None and normalized in known_sports:
                return normalized

        text = self._market_search_text(market)
        if not text:
            return None
        tokens = self._market_search_tokens(text)

        for sport, keywords in self._keyword_map(known_sports).items():
            if any(self._keyword_matches_text(keyword, text, tokens) for keyword in keywords):
                return sport

        return None

    @classmethod
    def _keyword_map(cls, sports: set[str]) -> dict[str, set[str]]:
        keywords_by_sport: dict[str, set[str]] = {}
        for sport in sports:
            keywords = {sport, sport.replace("-", " "), sport.replace("_", " ")}
            keywords.update(_SPORT_ALIASES.get(sport, set()))
            keywords_by_sport[sport] = {keyword.lower() for keyword in keywords if keyword}
        return keywords_by_sport

    @classmethod
    def _parse_token_ids(cls, raw_token_ids: Any) -> list[str]:
        token_ids = raw_token_ids
        if isinstance(raw_token_ids, str):
            try:
                token_ids = json.loads(raw_token_ids)
            except json.JSONDecodeError as exc:
                raise ValueError("Invalid clobTokenIds.") from exc

        if not isinstance(token_ids, list):
            raise ValueError("Invalid clobTokenIds.")

        parsed = [str(token_id) for token_id in token_ids if str(token_id).strip()]
        if len(parsed) < 2:
            raise ValueError("Invalid clobTokenIds.")
        return parsed

    @classmethod
    def _extract_market_tag_ids(cls, market: dict[str, Any]) -> set[str]:
        tag_ids = cls._extract_tag_ids(market.get("tags"))
        events = market.get("events")
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict):
                    tag_ids.update(cls._extract_tag_ids(event.get("tags")))
        return tag_ids

    @classmethod
    def _extract_tag_ids(cls, raw_tags: Any) -> set[str]:
        if isinstance(raw_tags, dict):
            raw_tags = [raw_tags]

        if isinstance(raw_tags, str):
            return cls._coerce_tag_ids(raw_tags)

        if not isinstance(raw_tags, list):
            return set()

        tag_ids: set[str] = set()
        for tag in raw_tags:
            if isinstance(tag, dict):
                tag_ids.update(cls._coerce_tag_ids(tag.get("id")))
                tag_ids.update(cls._coerce_tag_ids(tag.get("tag_id")))
                tag_ids.update(cls._coerce_tag_ids(tag.get("tags")))
            elif isinstance(tag, str):
                tag_ids.update(cls._coerce_tag_ids(tag))
        return tag_ids

    @staticmethod
    def _coerce_tag_ids(raw_value: Any) -> set[str]:
        if raw_value is None:
            return set()

        if isinstance(raw_value, (list, tuple, set)):
            tag_ids: set[str] = set()
            for item in raw_value:
                tag_ids.update(PolymarketClient._coerce_tag_ids(item))
            return tag_ids

        raw_text = str(raw_value).strip().lower()
        if not raw_text:
            return set()

        return {part.strip() for part in raw_text.split(",") if part.strip()}

    @staticmethod
    def _normalize_sport_name(raw_value: Any) -> str | None:
        if raw_value is None:
            return None
        normalized = str(raw_value).strip().lower().replace(" ", "-")
        if not normalized:
            return None
        return normalized

    @staticmethod
    def _first_event_value(market: dict[str, Any], field: str) -> Any:
        events = market.get("events")
        if not isinstance(events, list):
            return None
        for event in events:
            if isinstance(event, dict) and event.get(field) is not None:
                return event.get(field)
        return None

    @classmethod
    def _market_search_text(cls, market: dict[str, Any]) -> str:
        text_parts = [
            market.get("question"),
            market.get("title"),
            market.get("description"),
            market.get("slug"),
            market.get("groupItemTitle"),
        ]

        events = market.get("events")
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict):
                    text_parts.extend(
                        [
                            event.get("title"),
                            event.get("description"),
                            event.get("slug"),
                            event.get("ticker"),
                            event.get("subtitle"),
                        ]
                    )

        return " ".join(str(part).lower() for part in text_parts if part)

    @staticmethod
    def _market_search_tokens(text: str) -> set[str]:
        return {token for token in re.split(r"[^a-z0-9]+", text.lower()) if token}

    @staticmethod
    def _keyword_matches_text(keyword: str, text: str, tokens: set[str]) -> bool:
        normalized = keyword.strip().lower()
        if not normalized:
            return False
        if " " in normalized:
            return normalized in text
        return normalized in tokens

    @staticmethod
    def _optional_text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        return text


def filter_markets_by_horizon(
    markets: list[MarketCandidateEvent],
    *,
    max_horizon_hours: int,
    now: datetime | None = None,
) -> tuple[list[MarketCandidateEvent], int]:
    """Keep only markets resolving within the configured short horizon window."""

    horizon_hours = max(int(max_horizon_hours), 1)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    deadline = current_time + timedelta(hours=horizon_hours)

    kept: list[MarketCandidateEvent] = []
    filtered_out = 0
    for market in markets:
        resolve_time = market.resolve_time
        if resolve_time.tzinfo is None:
            resolve_time = resolve_time.replace(tzinfo=timezone.utc)

        if resolve_time < current_time or resolve_time > deadline:
            filtered_out += 1
            continue
        kept.append(market)
    return kept, filtered_out
