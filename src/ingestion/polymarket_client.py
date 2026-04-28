from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any

import httpx
import structlog

from src.events.schemas import MarketCandidateEvent
from src.ingestion.gamma_client import GammaAPIError, PolymarketGammaClient, RawMarket

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
SPORTS_ENDPOINT = f"{GAMMA_BASE}/sports"
MARKETS_ENDPOINT = f"{GAMMA_BASE}/markets"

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
    def __init__(
        self,
        timeout: float = 10.0,
        gamma_client: PolymarketGammaClient | None = None,
    ):
        self.timeout = timeout
        self._gamma = gamma_client or PolymarketGammaClient(timeout=timeout)

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            sports_tags_by_id = await self._fetch_sports_tags_by_id(client)
        raw_markets = await self._fetch_raw_markets()

        parsed: list[MarketCandidateEvent] = []
        parse_error_counts: dict[str, int] = {}
        for market in raw_markets:
            sport = self._resolve_raw_market_sport(market, sports_tags_by_id)
            if sport is None:
                continue

            try:
                parsed.append(self._parse_raw_market(market, sport))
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

    async def _fetch_raw_markets(self) -> list[RawMarket]:
        try:
            return await self._gamma.fetch_markets(active_only=True)
        except GammaAPIError as exc:
            raise PolymarketAPIError(str(exc)) from exc

    def _parse_raw_market(
        self,
        market: RawMarket,
        sport: str,
    ) -> MarketCandidateEvent:
        implied_prob_yes = float(market.yes_price)
        if not (0.0 <= implied_prob_yes <= 1.0):
            raise ValueError("Invalid implied probability range.")

        resolve_time = market.closes_at
        if resolve_time.tzinfo is None:
            resolve_time = resolve_time.replace(tzinfo=timezone.utc)
        game_start_time = market.game_start_time
        if game_start_time is not None and game_start_time.tzinfo is None:
            game_start_time = game_start_time.replace(tzinfo=timezone.utc)

        return MarketCandidateEvent(
            market_id=market.market_id,
            condition_id=market.condition_id,
            token_yes=market.token_yes,
            token_no=market.token_no,
            sport=sport,
            market_question=market.question,
            spread=0.0,
            liquidity=market.liquidity,
            volume=market.volume,
            resolve_time=resolve_time,
            implied_prob_yes=implied_prob_yes,
            game_start_time=game_start_time,
        )

    def _resolve_raw_market_sport(
        self,
        market: RawMarket,
        sports_tags_by_id: dict[str, str],
    ) -> str | None:
        tag_ids = market.tags
        for tag_id in tag_ids:
            sport = sports_tags_by_id.get(tag_id)
            if sport is not None:
                return sport

        known_sports = set(sports_tags_by_id.values())
        text = market.question.lower()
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


def filter_markets_by_horizon(
    markets: list[MarketCandidateEvent],
    *,
    max_horizon_hours: int,
    now: datetime | None = None,
) -> tuple[list[MarketCandidateEvent], int]:
    """Keep only markets starting/resolving within the configured short horizon window."""

    horizon_hours = max(int(max_horizon_hours), 1)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    deadline = current_time + timedelta(hours=horizon_hours)

    kept: list[MarketCandidateEvent] = []
    filtered_out = 0
    for market in markets:
        market_time = market.game_start_time or market.resolve_time
        if market_time.tzinfo is None:
            market_time = market_time.replace(tzinfo=timezone.utc)

        if market_time < current_time or market_time > deadline:
            filtered_out += 1
            continue
        kept.append(market)
    return kept, filtered_out


def filter_markets_for_live_trading(
    markets: list[MarketCandidateEvent],
    *,
    start_window_hours: float = 1.0,
    max_elapsed_fraction: float = 1.0 / 3,
    missing_start_horizon_hours: float = 3.0,
    now: datetime | None = None,
) -> tuple[list[MarketCandidateEvent], int]:
    """Keep markets starting within start_window_hours OR already started with ≤ max_elapsed_fraction elapsed.

    Two conditions for keeping a market:
    1. Not yet started, but game_start_time is within start_window_hours from now.
    2. Already started, and elapsed fraction of duration is ≤ max_elapsed_fraction (default 1/3).
    """
    start_window_hours = max(float(start_window_hours), 0.0)
    max_elapsed_fraction = min(max(float(max_elapsed_fraction), 0.0), 1.0)
    missing_start_horizon_hours = max(float(missing_start_horizon_hours), 0.0)

    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    start_deadline = current_time + timedelta(hours=start_window_hours)
    missing_start_deadline = current_time + timedelta(hours=missing_start_horizon_hours)

    kept: list[MarketCandidateEvent] = []
    filtered_out = 0
    for market in markets:
        game_start = market.game_start_time
        resolve = market.resolve_time
        if game_start is not None and game_start.tzinfo is None:
            game_start = game_start.replace(tzinfo=timezone.utc)
        if resolve.tzinfo is None:
            resolve = resolve.replace(tzinfo=timezone.utc)

        if resolve <= current_time:
            filtered_out += 1
            continue

        if game_start is None:
            if resolve <= missing_start_deadline:
                kept.append(market)
            else:
                filtered_out += 1
            continue

        if game_start > current_time:
            if game_start <= start_deadline:
                kept.append(market)
            else:
                filtered_out += 1
        else:
            duration = (resolve - game_start).total_seconds()
            if duration <= 0:
                filtered_out += 1
                continue
            elapsed_frac = (current_time - game_start).total_seconds() / duration
            if elapsed_frac <= max_elapsed_fraction:
                kept.append(market)
            else:
                filtered_out += 1

    return kept, filtered_out
