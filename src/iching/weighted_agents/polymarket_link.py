from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import re
from typing import Any, Literal, cast
from urllib.parse import parse_qs, urlparse

import httpx

GAMMA_BASE = "https://gamma-api.polymarket.com"

_POLYMARKET_HOSTS = frozenset({"polymarket.com", "www.polymarket.com"})
_GAMMA_HOSTS = frozenset({"gamma-api.polymarket.com", "www.gamma-api.polymarket.com"})
_MAX_REASONABLE_REMAINING_MINUTES = 8 * 60
_DEFAULT_ESTIMATED_DURATION_MINUTES = 150
_SPORT_DURATION_MINUTES: dict[str, int] = {
    "soccer": 110,
    "football": 110,
    "nba": 140,
    "ncaab": 140,
    "basketball": 140,
    "nfl": 210,
    "ncaaf": 210,
    "mlb": 210,
    "baseball": 210,
    "tennis": 150,
    "esports": 150,
    "esport": 150,
    "dota": 150,
    "cs2": 150,
    "valorant": 150,
}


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
    sport_hint: str | None = None
    estimated_duration_minutes: int | None = None

    def minutes_remaining(self, now: datetime | None = None) -> int | None:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)

        candidates: list[int] = []

        remaining_from_end = _minutes_between(current, self.end_time)
        if remaining_from_end is not None:
            if 0 <= remaining_from_end <= _MAX_REASONABLE_REMAINING_MINUTES:
                candidates.append(remaining_from_end)
            elif remaining_from_end <= 0:
                candidates.append(0)

        if self.game_start_time is not None:
            duration_min = self.estimated_duration_minutes or _DEFAULT_ESTIMATED_DURATION_MINUTES
            estimated_end = self.game_start_time + timedelta(minutes=duration_min)
            remaining_from_estimate = _minutes_between(current, estimated_end)
            if remaining_from_estimate is not None:
                if 0 <= remaining_from_estimate <= _MAX_REASONABLE_REMAINING_MINUTES:
                    candidates.append(remaining_from_estimate)
                elif remaining_from_estimate <= 0:
                    candidates.append(0)

        if not candidates:
            return None
        return min(candidates)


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
        sport_hint = _extract_sport_hint(market=market, event=event, link=link, question=question)
        estimated_duration_minutes = _estimate_duration_minutes(sport_hint)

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
            sport_hint=sport_hint,
            estimated_duration_minutes=estimated_duration_minutes,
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


def _minutes_between(start: datetime, end: datetime | None) -> int | None:
    if end is None:
        return None
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    delta_seconds = (end - start).total_seconds()
    if delta_seconds <= 0:
        return 0
    return int(math.ceil(delta_seconds / 60.0))


def _extract_sport_hint(*, market: dict[str, Any], event: dict[str, Any] | None, link: str, question: str) -> str | None:
    candidate_parts: list[str] = []
    candidate_parts.append(str(market.get("sportsMarketType") or "").strip().lower())
    candidate_parts.append(str((event or {}).get("sport") or "").strip().lower())

    if event:
        metadata = event.get("eventMetadata")
        if isinstance(metadata, dict):
            candidate_parts.append(str(metadata.get("league") or "").strip().lower())

    parsed = urlparse(link)
    path_segments = [segment.strip().lower() for segment in parsed.path.split("/") if segment.strip()]
    candidate_parts.extend(path_segments)
    candidate_parts.append(question.lower())

    merged = " ".join(part for part in candidate_parts if part)
    if not merged:
        return None

    for keyword in _SPORT_DURATION_MINUTES:
        if keyword in merged:
            return keyword
    return None


def _estimate_duration_minutes(sport_hint: str | None) -> int:
    if sport_hint is None:
        return _DEFAULT_ESTIMATED_DURATION_MINUTES
    key = sport_hint.strip().lower()
    for keyword, minutes in _SPORT_DURATION_MINUTES.items():
        if keyword in key:
            return minutes
    return _DEFAULT_ESTIMATED_DURATION_MINUTES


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
