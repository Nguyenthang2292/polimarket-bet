from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any, Protocol, cast

import structlog

from src.manual_signal.market_lookup import PolymarketMarketLookup
from src.manual_signal.models import TimeCheckResult, parse_match_input
from src.manual_signal.polymarket_link import (
    PolymarketLinkResolver,
    _SPORT_DURATION_MINUTES,
    is_supported_polymarket_link,
)

logger = structlog.get_logger()

_NOT_FOUND_ERROR = "Khong tim thay tran dau dang dien ra"
_MAX_FUTURE_START_BUFFER = timedelta(minutes=30)
_SPORT_PERIOD_MINUTES: dict[str, list[int]] = {
    "soccer": [45, 45],
    "football": [45, 45],
    "nba": [12, 12, 12, 12],
    "basketball": [12, 12, 12, 12],
    "ncaab": [20, 20],
    "nfl": [15, 15, 15, 15],
    "ncaaf": [15, 15, 15, 15],
}
_ORDINAL_PERIOD_RE = re.compile(
    r"\b(\d+)(?:st|nd|rd|th)?\s*(half|quarter|period|set|map|game)\b",
    re.IGNORECASE,
)
_KEYWORD_NUMBER_PERIOD_RE = re.compile(r"\b(half|quarter|period|set|map|game)\s*(\d+)\b", re.IGNORECASE)
_Q_PATTERN_RE = re.compile(r"\bQ(\d+)\b", re.IGNORECASE)
EARLY_MATCH_THRESHOLD = 0.60


class _GeminiSearchClientLike(Protocol):
    async def complete_with_search(self, prompt: str) -> str:
        ...


class TimeChecker:
    def __init__(
        self,
        gemini_client: _GeminiSearchClientLike,
        market_lookup: PolymarketMarketLookup,
        link_resolver: PolymarketLinkResolver | None = None,
    ) -> None:
        self._client = gemini_client
        self._market_lookup = market_lookup
        self._link_resolver = link_resolver or PolymarketLinkResolver()

    async def check(self, match_input: str) -> TimeCheckResult:
        logger.info("time_checker.start", match_input=match_input)
        normalized_input = str(match_input or "").strip()
        if is_supported_polymarket_link(normalized_input):
            return await self._check_from_link(normalized_input)

        try:
            prompt = self._build_prompt(normalized_input)
            raw = await asyncio.wait_for(self._client.complete_with_search(prompt), timeout=60.0)
            parsed = self._parse_gemini_response(raw)

            found = self._coerce_bool(parsed.get("found"))
            confidence = self._coerce_confidence(parsed.get("confidence"))
            period = self._coerce_optional_text(parsed.get("period"))
            minutes_remaining = self._coerce_optional_int(parsed.get("minutes_remaining"))

            logger.info(
                "time_checker.gemini_result",
                match_input=normalized_input,
                found=found,
                confidence=confidence,
                period=period,
                minutes_remaining=minutes_remaining,
            )

            if not found or confidence < 0.50:
                logger.info("time_checker.not_found", match_input=normalized_input, confidence=confidence)
                return TimeCheckResult(
                    match_input=normalized_input,
                    found=False,
                    period=None,
                    minutes_remaining=None,
                    match_confidence=confidence,
                    polymarket_confirmed=False,
                    polymarket_market_id=None,
                    error=_NOT_FOUND_ERROR,
                )

            match = parse_match_input(normalized_input)
            lookup_result = await self._market_lookup.lookup(match)
            polymarket_market_id = lookup_result.market_id
            elapsed_pct, elapsed_estimated = self._compute_elapsed_from_gemini(
                period=period,
                minutes_remaining=minutes_remaining,
                league=self._coerce_optional_text(parsed.get("league")),
            )
            result = TimeCheckResult(
                match_input=normalized_input,
                found=True,
                period=period,
                minutes_remaining=minutes_remaining,
                match_confidence=confidence,
                polymarket_confirmed=polymarket_market_id is not None,
                polymarket_market_id=polymarket_market_id,
                error=None,
                elapsed_pct=elapsed_pct,
                elapsed_pct_estimated=elapsed_estimated,
            )
            logger.info(
                "time_checker.completed",
                match_input=normalized_input,
                polymarket_confirmed=result.polymarket_confirmed,
                polymarket_market_id=result.polymarket_market_id,
            )
            return result
        except TimeoutError:
            logger.warning("time_checker.timeout", match_input=normalized_input)
            return TimeCheckResult(
                match_input=normalized_input,
                found=False,
                period=None,
                minutes_remaining=None,
                match_confidence=0.0,
                polymarket_confirmed=False,
                polymarket_market_id=None,
                error="Gemini API timeout - vui long thu lai",
            )
        except Exception as exc:
            logger.warning("time_checker.failed", match_input=normalized_input, error=f"{type(exc).__name__}: {exc}")
            return TimeCheckResult(
                match_input=normalized_input,
                found=False,
                period=None,
                minutes_remaining=None,
                match_confidence=0.0,
                polymarket_confirmed=False,
                polymarket_market_id=None,
                error=str(exc) or f"{type(exc).__name__}",
            )

    async def _check_from_link(self, market_link: str) -> TimeCheckResult:
        try:
            linked_market = await self._link_resolver.resolve(market_link)
        except Exception as exc:
            logger.warning("time_checker.link_resolve_failed", market_link=market_link, error=f"{type(exc).__name__}: {exc}")
            return TimeCheckResult(
                match_input=market_link,
                found=False,
                period=None,
                minutes_remaining=None,
                match_confidence=0.0,
                polymarket_confirmed=False,
                polymarket_market_id=None,
                error=str(exc) or f"{type(exc).__name__}",
            )

        now = datetime.now(timezone.utc)
        if (
            linked_market.game_start_time is not None
            and linked_market.game_start_time - now > _MAX_FUTURE_START_BUFFER
        ):
            logger.info(
                "time_checker.link_not_started_yet",
                market_link=market_link,
                market_id=linked_market.market_id,
                game_start_time=linked_market.game_start_time.isoformat(),
            )
            return TimeCheckResult(
                match_input=market_link,
                found=False,
                period=None,
                minutes_remaining=None,
                match_confidence=1.0,
                polymarket_confirmed=True,
                polymarket_market_id=linked_market.market_id,
                error=_NOT_FOUND_ERROR,
            )

        minutes_remaining = linked_market.minutes_remaining(now=now)
        found = bool(linked_market.is_live)
        if found and minutes_remaining == 0 and linked_market.end_time is not None:
            found = False

        if not found:
            return TimeCheckResult(
                match_input=market_link,
                found=False,
                period=None,
                minutes_remaining=None,
                match_confidence=1.0,
                polymarket_confirmed=True,
                polymarket_market_id=linked_market.market_id,
                error=_NOT_FOUND_ERROR,
            )

        elapsed_pct, elapsed_estimated = self._compute_elapsed_from_link(
            linked_market=linked_market,
            minutes_remaining=minutes_remaining,
            now=now,
        )

        return TimeCheckResult(
            match_input=market_link,
            found=True,
            period=linked_market.period or "Live",
            minutes_remaining=minutes_remaining,
            match_confidence=1.0,
            polymarket_confirmed=True,
            polymarket_market_id=linked_market.market_id,
            error=None,
            elapsed_pct=elapsed_pct,
            elapsed_pct_estimated=elapsed_estimated,
        )

    def _compute_elapsed_from_link(
        self,
        linked_market: Any,
        minutes_remaining: int | None,
        now: datetime,
    ) -> tuple[float | None, bool]:
        total = linked_market.estimated_duration_minutes
        if not total:
            return None, False

        if minutes_remaining is not None:
            elapsed_min = total - minutes_remaining
            return max(0.0, min(1.0, elapsed_min / total)), False

        if linked_market.game_start_time is not None:
            elapsed_min = (now - linked_market.game_start_time).total_seconds() / 60.0
            return max(0.0, min(1.0, elapsed_min / total)), False

        return None, False

    def _compute_elapsed_from_gemini(
        self,
        period: str | None,
        minutes_remaining: int | None,
        league: str | None,
    ) -> tuple[float | None, bool]:
        if period is None:
            return None, False

        upper = period.strip().upper()
        if self._is_regulation_complete_period(upper):
            return 1.0, False

        sport_hint = self._infer_sport_from_league(league)
        period_structure = _SPORT_PERIOD_MINUTES.get(sport_hint or "", [])
        parsed = self._parse_period_index(period)

        if parsed is not None and period_structure:
            period_idx, _ = parsed
            period_idx = max(1, min(period_idx, len(period_structure)))
            completed_mins = sum(period_structure[: period_idx - 1])
            current_period_dur = period_structure[period_idx - 1]
            mins_remaining_in_period = minutes_remaining if minutes_remaining is not None else 0
            elapsed_in_current = max(0, current_period_dur - mins_remaining_in_period)
            total_elapsed = completed_mins + elapsed_in_current
            total_duration = sum(period_structure)
            if total_duration <= 0:
                return None, False
            return max(0.0, min(1.0, total_elapsed / total_duration)), False

        if parsed is not None:
            period_idx, total_periods = parsed
            if total_periods:
                heuristic = (period_idx - 0.5) / total_periods
                return max(0.0, min(1.0, heuristic)), True

        return None, False

    @staticmethod
    def _infer_sport_from_league(league: str | None) -> str | None:
        if not league:
            return None

        text = league.strip().lower()
        for keyword in _SPORT_DURATION_MINUTES:
            if keyword in text:
                return keyword

        if any(
            keyword in text
            for keyword in (
                "premier league",
                "la liga",
                "bundesliga",
                "serie a",
                "ligue 1",
                "champions league",
            )
        ):
            return "soccer"

        if any(
            keyword in text
            for keyword in (
                "lck",
                "lpl",
                "lec",
                "lcs",
                "league of legends",
                "dota",
                "cct",
                "blast",
                "iem",
            )
        ):
            return "esports"

        return None

    @staticmethod
    def _is_regulation_complete_period(period_text: str) -> bool:
        upper = period_text.upper()
        if any(term in upper for term in ("EXTRA TIME", "OVERTIME", "PENALTIES", "PENALTY")):
            return True
        return re.search(r"\bOT\b", upper) is not None

    @staticmethod
    def _parse_period_index(period: str) -> tuple[int, int | None] | None:
        text = period.strip()
        if not text:
            return None

        upper = text.upper()
        if TimeChecker._is_regulation_complete_period(upper):
            return None

        if "HALF TIME" in upper or "HALFTIME" in upper:
            return (1, 2)

        q_match = _Q_PATTERN_RE.search(text)
        if q_match:
            idx = int(q_match.group(1))
            return (idx, 4)

        ordinal_match = _ORDINAL_PERIOD_RE.search(text)
        if ordinal_match:
            idx = int(ordinal_match.group(1))
            keyword = ordinal_match.group(2).lower()
            if keyword == "half":
                return (idx, 2)
            if keyword == "quarter":
                return (idx, 4)
            if keyword in {"set", "map", "game", "period"}:
                return (idx, None)

        keyword_number_match = _KEYWORD_NUMBER_PERIOD_RE.search(text)
        if keyword_number_match:
            keyword = keyword_number_match.group(1).lower()
            idx = int(keyword_number_match.group(2))
            if keyword == "half":
                return (idx, 2)
            if keyword == "quarter":
                return (idx, 4)
            if keyword in {"set", "map", "game", "period"}:
                return (idx, None)

        return None

    @staticmethod
    def _build_prompt(match_input: str) -> str:
        return (
            f'Search for the current live status of this match: "{match_input}"\n\n'
            "Return ONLY valid JSON (no markdown fences, no extra text):\n"
            "{\n"
            '  "found": true|false,\n'
            '  "period": "2nd Half",\n'
            '  "minutes_remaining": 35,\n'
            '  "match_name": "Team A vs Team B",\n'
            '  "league": "Premier League",\n'
            '  "confidence": 0.85,\n'
            '  "reason": "brief explanation"\n'
            "}\n\n"
            "Rules:\n"
            '- "found" = true only if the match is actively in progress RIGHT NOW\n'
            '- "period" examples: "1st Half", "2nd Half", "Half Time", "Q1"..."Q4", "Set 1"..."Set 5", "Extra Time", "Penalties"\n'
            '- "minutes_remaining" = minutes left in the current period/half (null if unknown or between periods)\n'
            '- "confidence" = how certain you are this is the correct live match (0.0-1.0)\n'
            '- If match not found or not live: set found=false, period=null, minutes_remaining=null'
        )

    @classmethod
    def _parse_gemini_response(cls, raw: str) -> dict[str, Any]:
        payload_obj: object = cls._extract_json_payload(raw)
        if isinstance(payload_obj, list):
            payload_list = cast(list[object], payload_obj)
            first_dict: dict[str, Any] | None = next(
                (cast(dict[str, Any], item) for item in payload_list if isinstance(item, dict)),
                None,
            )
            payload_obj = first_dict

        if not isinstance(payload_obj, dict):
            raise ValueError("Gemini time-check response does not contain a JSON object")

        payload = cast(dict[str, Any], payload_obj)

        return {
            "found": cls._coerce_bool(payload.get("found")),
            "period": cls._coerce_optional_text(payload.get("period")),
            "minutes_remaining": cls._coerce_optional_int(payload.get("minutes_remaining")),
            "confidence": cls._coerce_confidence(payload.get("confidence")),
            "match_name": cls._coerce_optional_text(payload.get("match_name")),
            "league": cls._coerce_optional_text(payload.get("league")),
            "reason": cls._coerce_optional_text(payload.get("reason")),
        }

    @staticmethod
    def _extract_json_payload(raw: str) -> Any:
        text = str(raw or "").strip()
        if not text:
            raise ValueError("Gemini time-check response is empty")

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", text)
            if match is None:
                raise ValueError("Gemini time-check response does not contain JSON") from None
            return json.loads(match.group(1))

    @staticmethod
    def _coerce_bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        return str(value).strip().lower() in {"1", "true", "yes", "live"}

    @staticmethod
    def _coerce_confidence(value: Any) -> float:
        if isinstance(value, (int, float)):
            parsed = float(value)
        elif value is None:
            return 0.0
        else:
            match = re.search(r"-?\d+(?:\.\d+)?", str(value))
            if match is None:
                return 0.0
            parsed = float(match.group(0))
        if parsed > 1.0:
            parsed /= 100.0
        return max(0.0, min(1.0, parsed))

    @staticmethod
    def _coerce_optional_text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _coerce_optional_int(value: Any) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return int(value)
        match = re.search(r"-?\d+", str(value))
        if match is None:
            return None
        return int(match.group(0))
