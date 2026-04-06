from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import re
from typing import Any, Literal, cast
from urllib.parse import parse_qs, urlparse

import httpx

GAMMA_BASE = "https://gamma-api.polymarket.com"

_POLYMARKET_HOSTS = frozenset({"polymarket.com", "www.polymarket.com"})
_GAMMA_HOSTS = frozenset({"gamma-api.polymarket.com", "www.gamma-api.polymarket.com"})


@dataclass(slots=True)
class PolymarketLinkMarket:
    input_link: str
    slug: str
    market_id: str
    question: str
    home_team: str
    away_team: str
    league: str
    period: str | None
    is_live: bool
    closed: bool
    game_start_time: datetime | None
    end_time: datetime | None

    def minutes_remaining(self, now: datetime | None = None) -> int | None:
        if self.end_time is None:
            return None
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        delta_seconds = (self.end_time - current).total_seconds()
        if delta_seconds <= 0:
            return 0
        return int(math.ceil(delta_seconds / 60.0))


@dataclass(slots=True)
class _ParsedReference:
    kind: Literal["slug", "market_id"]
    value: str


class PolymarketLinkResolver:
    def __init__(self, *, timeout: float = 10.0, gamma_base: str = GAMMA_BASE) -> None:
        self._timeout = timeout
        self._gamma_base = gamma_base.rstrip("/")

    async def resolve(self, link: str) -> PolymarketLinkMarket:
        reference = self._parse_reference(link)
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            if reference.kind == "market_id":
                market = await self._fetch_market_by_id(client, reference.value)
            else:
                market = await self._fetch_market_by_slug(client, reference.value)

        return self._to_link_market(link, market, fallback_slug=reference.value if reference.kind == "slug" else None)

    @staticmethod
    def _parse_reference(link: str) -> _ParsedReference:
        raw = str(link or "").strip()
        if not raw:
            raise ValueError("Please enter a Polymarket link")

        parsed = urlparse(raw)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Invalid link. Please provide a full Polymarket URL")

        host = parsed.netloc.lower()
        segments = [segment.strip() for segment in parsed.path.split("/") if segment.strip()]
        query = parse_qs(parsed.query)

        if host in _POLYMARKET_HOSTS:
            query_slug = _first_query_value(query, "slug")
            if query_slug:
                return _ParsedReference(kind="slug", value=query_slug)
            query_market_id = _first_query_value(query, "market_id") or _first_query_value(query, "id")
            if query_market_id:
                return _ParsedReference(kind="market_id", value=query_market_id)
            if not segments:
                raise ValueError("Could not extract slug from Polymarket link")
            return _ParsedReference(kind="slug", value=segments[-1])

        if host in _GAMMA_HOSTS:
            raise ValueError("Only polymarket.com links are supported (gamma-api links are not supported)")

        raise ValueError("Only polymarket.com links are supported")

    async def _fetch_market_by_id(self, client: httpx.AsyncClient, market_id: str) -> dict[str, Any]:
        response = await client.get(f"{self._gamma_base}/markets/{market_id}")
        if response.status_code != 200:
            raise ValueError("Market not found for the provided link")
        payload_obj: object = response.json()
        if not isinstance(payload_obj, dict):
            raise ValueError("Invalid market payload")
        payload = cast(dict[str, Any], payload_obj)
        return payload

    async def _fetch_market_by_slug(self, client: httpx.AsyncClient, slug: str) -> dict[str, Any]:
        response = await client.get(f"{self._gamma_base}/markets", params={"slug": slug})
        if response.status_code != 200:
            raise ValueError("Market not found for the provided slug")
        payload_obj: object = response.json()
        if not isinstance(payload_obj, list) or not payload_obj:
            raise ValueError("No markets matched the provided link")

        payload_list = cast(list[object], payload_obj)
        payload: list[dict[str, Any]] = []
        for item_obj in payload_list:
            if isinstance(item_obj, dict):
                payload.append(cast(dict[str, Any], item_obj))

        if not payload:
            raise ValueError("No valid market found in slug results")

        def score(item: dict[str, Any]) -> tuple[int, float]:
            active = _coerce_bool(item.get("active"))
            closed = _coerce_bool(item.get("closed"))
            liquidity = _coerce_float(item.get("liquidityNum"))
            if liquidity is None:
                liquidity = _coerce_float(item.get("liquidity"))
            return (1 if active and not closed else 0, liquidity or 0.0)

        sorted_items = sorted(payload, key=score, reverse=True)
        if not sorted_items:
            raise ValueError("No valid market found in slug results")
        return sorted_items[0]

    @staticmethod
    def _to_link_market(link: str, market: dict[str, Any], *, fallback_slug: str | None = None) -> PolymarketLinkMarket:
        market_id = str(market.get("id") or "").strip()
        if not market_id:
            raise ValueError("Returned market has no id")

        question = str(market.get("question") or market.get("title") or "").strip()
        slug = str(market.get("slug") or "").strip() or str(fallback_slug or "").strip()
        if not slug:
            raise ValueError("Returned market has no slug")

        outcomes = _parse_outcomes(market.get("outcomes"))
        teams_from_outcomes = _teams_from_outcomes(outcomes)
        if teams_from_outcomes is not None:
            home_team, away_team = teams_from_outcomes
        else:
            teams_from_question = _teams_from_question(question)
            if teams_from_question is None:
                raise ValueError("Could not extract teams from market link")
            home_team, away_team = teams_from_question

        event = _primary_event(market)
        league = _extract_league(market, event, question)
        period = _extract_period(event)

        closed = _coerce_bool(market.get("closed"))
        if event:
            closed = closed or _coerce_bool(event.get("closed")) or _coerce_bool(event.get("ended"))

        live_event_flag = None
        if event and "live" in event:
            live_event_flag = _coerce_bool(event.get("live"))

        if live_event_flag is not None:
            is_live = bool(live_event_flag and not closed)
        else:
            is_live = bool(_coerce_bool(market.get("active")) and not closed)

        game_start_time = _parse_datetime(
            market.get("gameStartTime")
            or (event.get("startTime") if event else None)
            or (event.get("startDate") if event else None)
            or market.get("startDate")
        )
        end_time = _parse_datetime(market.get("endDate") or (event.get("endDate") if event else None))

        return PolymarketLinkMarket(
            input_link=link,
            slug=slug,
            market_id=market_id,
            question=question,
            home_team=home_team,
            away_team=away_team,
            league=league,
            period=period,
            is_live=is_live,
            closed=closed,
            game_start_time=game_start_time,
            end_time=end_time,
        )


def is_supported_polymarket_link(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return False
    host = parsed.netloc.lower()
    return host in _POLYMARKET_HOSTS


def _first_query_value(values: dict[str, list[str]], key: str) -> str | None:
    raw_list = values.get(key)
    if not raw_list:
        return None
    text = str(raw_list[0]).strip()
    return text or None


def _parse_outcomes(raw_outcomes: Any) -> list[str]:
    outcomes = raw_outcomes
    if isinstance(raw_outcomes, str):
        try:
            outcomes = json.loads(raw_outcomes)
        except (ValueError, json.JSONDecodeError):
            return []
    if not isinstance(outcomes, list):
        return []
    outcomes_list = cast(list[object], outcomes)
    parsed: list[str] = []
    for item in outcomes_list:
        text = str(item).strip()
        if text:
            parsed.append(text)
    return parsed


def _teams_from_outcomes(outcomes: list[str]) -> tuple[str, str] | None:
    if len(outcomes) < 2:
        return None
    home_team = outcomes[0].strip()
    away_team = outcomes[1].strip()
    if not home_team or not away_team:
        return None

    pair = {home_team.casefold(), away_team.casefold()}
    if pair <= {"yes", "no"}:
        return None
    return home_team, away_team


def _teams_from_question(question: str) -> tuple[str, str] | None:
    text = question.strip()
    if not text:
        return None

    text = re.sub(r"(?i)^[^:]{1,40}:\s*", "", text).strip() or text
    text = text.split(" - ", 1)[0].strip()
    text = re.sub(r"(?i)\s*\(bo\d+\)", "", text).strip()

    match = re.search(r"(?i)^(.+?)\s+vs\.?\s+(.+)$", text)
    if match is None:
        return None

    home_team = _clean_team_name(match.group(1))
    away_team = _clean_team_name(match.group(2))
    if not home_team or not away_team:
        return None
    return home_team, away_team


def _clean_team_name(value: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r"\s+", " ", text)
    return text.strip(" -_:/")


def _primary_event(market: dict[str, Any]) -> dict[str, Any] | None:
    events_obj = market.get("events")
    if not isinstance(events_obj, list):
        return None
    events = cast(list[object], events_obj)
    for event_obj in events:
        if isinstance(event_obj, dict):
            return cast(dict[str, Any], event_obj)
    return None


def _extract_league(market: dict[str, Any], event: dict[str, Any] | None, question: str) -> str:
    if event:
        event_metadata = event.get("eventMetadata")
        if isinstance(event_metadata, dict):
            metadata = cast(dict[str, Any], event_metadata)
            league = str(metadata.get("league") or "").strip()
            if league:
                return league

    if " - " in question:
        right = question.split(" - ", 1)[1].strip()
        if right:
            return right

    event_title = str((event or {}).get("title") or "").strip()
    if " - " in event_title:
        right = event_title.split(" - ", 1)[1].strip()
        if right:
            return right

    return str(market.get("sportsMarketType") or "Polymarket").strip() or "Polymarket"


def _extract_period(event: dict[str, Any] | None) -> str | None:
    if not event:
        return None
    period = str(event.get("period") or "").strip()
    if period:
        return period
    score = str(event.get("score") or "").strip()
    return score or None


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "live"}


def _coerce_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None
