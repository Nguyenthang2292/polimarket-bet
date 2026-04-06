from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import re
from typing import Any, Protocol, cast
import unicodedata

import httpx
import structlog

from src.manual_signal.models import LiveBetCandidate

logger = structlog.get_logger()

_STOPWORDS = frozenset({
    "fc",
    "cf",
    "sc",
    "ac",
    "afc",
    "club",
    "team",
    "atp",
    "wta",
    "tour",
    "open",
})
_LIVE_STATUSES = frozenset({"live", "inprogress", "started", "1"})
_NOT_LIVE_STATUSES = frozenset({
    "closed",
    "complete",
    "completed",
    "ended",
    "finished",
    "cancelled",
    "canceled",
    "postponed",
    "suspended",
    "abandoned",
    "not_started",
})
_SPORTRADAR_ENDPOINTS: dict[str, str] = {
    "tennis": "https://api.sportradar.com/tennis/{access_level}/v3/{language}/schedules/live/summaries.json",
    "soccer": "https://api.sportradar.com/soccer/{access_level}/v4/{language}/schedules/live/schedules.json",
}


class LiveStateVerifier(Protocol):
    provider_name: str

    async def filter_live_candidates(self, candidates: list[LiveBetCandidate]) -> dict[str, bool | None]:
        ...


class _GeminiSearchClientLike(Protocol):
    async def complete_with_search(self, prompt: str) -> str:
        ...


@dataclass(slots=True)
class LiveEvent:
    sport: str
    home_name: str
    away_name: str
    status: str | None = None
    match_status: str | None = None


class GeminiSearchLiveStateVerifier:
    provider_name = "gemini_search"

    def __init__(
        self,
        gemini_client: _GeminiSearchClientLike,
        *,
        confidence_threshold: float = 0.60,
    ) -> None:
        self._client = gemini_client
        self._confidence_threshold = max(0.0, min(1.0, confidence_threshold))
        self._last_verification_sources: dict[str, str] = {}

    async def filter_live_candidates(self, candidates: list[LiveBetCandidate]) -> dict[str, bool | None]:
        if not candidates:
            self._last_verification_sources = {}
            return {}

        prompt = self._build_prompt(candidates)
        raw = await self._client.complete_with_search(prompt)
        results = self._parse_response(raw, candidates)
        self._last_verification_sources = {
            market_id: self.provider_name
            for market_id, verdict in results.items()
            if verdict is not None
        }
        return results

    def get_last_verification_sources(self) -> dict[str, str]:
        return dict(self._last_verification_sources)

    def _build_prompt(self, candidates: list[LiveBetCandidate]) -> str:
        lines: list[str] = []
        for candidate in candidates:
            lines.append(
                f'- market_id="{candidate.market_id}" | sport="{candidate.sport}" | '
                f'match="{candidate.home_team} vs {candidate.away_team}" | '
                f'question="{candidate.question}"'
            )

        joined = "\n".join(lines)
        return (
            "Determine whether each listed sporting event is truly live right now.\n"
            "Use Google Search grounding. 'Live' means the match/game is actively in progress now.\n"
            "Return ONLY valid JSON as an array. Do not include markdown fences.\n"
            "For each item, output:\n"
            '[{"market_id": "...", "is_live": true|false|null, "confidence": 0.0-1.0, "reason": "..."}]\n'
            "Use is_live=null when the search results are inconclusive or stale.\n"
            "Never infer from betting market timing alone.\n\n"
            f"Candidates:\n{joined}"
        )

    def _parse_response(
        self,
        raw: str,
        candidates: list[LiveBetCandidate],
    ) -> dict[str, bool | None]:
        candidate_ids = {candidate.market_id for candidate in candidates}
        results: dict[str, bool | None] = {candidate.market_id: None for candidate in candidates}
        payload_obj: object = self._extract_json_payload(raw)

        entries: list[dict[str, Any]] = []
        if isinstance(payload_obj, list):
            payload_list = cast(list[object], payload_obj)
            for item_obj in payload_list:
                if isinstance(item_obj, dict):
                    entries.append(cast(dict[str, Any], item_obj))
        elif isinstance(payload_obj, dict):
            payload_map = cast(dict[str, object], payload_obj)
            for market_id, value in payload_map.items():
                if isinstance(value, dict):
                    entry = cast(dict[str, Any], value).copy()
                    entry.setdefault("market_id", market_id)
                    entries.append(entry)

        for entry in entries:
            market_id = str(entry.get("market_id") or "").strip()
            if not market_id or market_id not in candidate_ids:
                continue

            is_live = entry.get("is_live")
            confidence = self._coerce_confidence(entry.get("confidence"))
            if is_live is None or confidence < self._confidence_threshold:
                results[market_id] = None
                continue
            if isinstance(is_live, bool):
                results[market_id] = is_live
                continue

            normalized = str(is_live).strip().lower()
            if normalized in {"true", "live", "yes"}:
                results[market_id] = True
            elif normalized in {"false", "not_live", "ended", "finished", "no"}:
                results[market_id] = False
            else:
                results[market_id] = None

        return results

    @staticmethod
    def _extract_json_payload(raw: str) -> object:
        text = raw.strip()
        if not text:
            raise ValueError("Gemini live-state response is empty")

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", text)
            if match is None:
                raise ValueError("Gemini live-state response does not contain JSON") from None
            return json.loads(match.group(1))

    @staticmethod
    def _coerce_confidence(value: Any) -> float:
        if isinstance(value, (int, float)):
            return max(0.0, min(1.0, float(value)))
        if value is None:
            return 0.0
        match = re.search(r"-?\d+(?:\.\d+)?", str(value))
        if match is None:
            return 0.0
        parsed = float(match.group(0))
        if parsed > 1.0:
            parsed /= 100.0
        return max(0.0, min(1.0, parsed))


class ChainLiveStateVerifier:
    def __init__(self, verifiers: list[LiveStateVerifier]) -> None:
        self._verifiers = list(verifiers)
        self._last_verification_sources: dict[str, str] = {}
        self.provider_name = " -> ".join(
            verifier.provider_name for verifier in self._verifiers if getattr(verifier, "provider_name", None)
        ) or "live_state_chain"

    async def filter_live_candidates(self, candidates: list[LiveBetCandidate]) -> dict[str, bool | None]:
        results: dict[str, bool | None] = {}
        sources: dict[str, str] = {}
        unresolved = list(candidates)

        for verifier in self._verifiers:
            if not unresolved:
                break
            try:
                partial = await verifier.filter_live_candidates(unresolved)
            except Exception as exc:
                logger.warning(
                    "live_state.provider_failed",
                    provider=verifier.provider_name,
                    error=f"{type(exc).__name__}: {exc}",
                )
                continue

            next_unresolved: list[LiveBetCandidate] = []
            for candidate in unresolved:
                verdict = partial.get(candidate.market_id)
                if verdict is None:
                    next_unresolved.append(candidate)
                else:
                    results[candidate.market_id] = verdict
                    sources[candidate.market_id] = verifier.provider_name
            unresolved = next_unresolved

        for candidate in unresolved:
            results[candidate.market_id] = None
        self._last_verification_sources = sources
        return results

    def get_last_verification_sources(self) -> dict[str, str]:
        return dict(self._last_verification_sources)


class SportradarLiveStateVerifier:
    provider_name = "sportradar"

    def __init__(
        self,
        *,
        api_key: str,
        access_level: str = "trial",
        language: str = "en",
        timeout: float = 10.0,
    ) -> None:
        self._api_key = api_key.strip()
        self._access_level = access_level.strip() or "trial"
        self._language = language.strip() or "en"
        self._timeout = timeout
        self._supported_sports = frozenset(_SPORTRADAR_ENDPOINTS)
        self._last_verification_sources: dict[str, str] = {}

    async def filter_live_candidates(self, candidates: list[LiveBetCandidate]) -> dict[str, bool | None]:
        results: dict[str, bool | None] = {}
        grouped: dict[str, list[LiveBetCandidate]] = defaultdict(list)
        for candidate in candidates:
            sport = candidate.sport.lower()
            if sport not in self._supported_sports:
                results[candidate.market_id] = None
                continue
            grouped[sport].append(candidate)

        if not grouped:
            self._last_verification_sources = {
                market_id: self.provider_name
                for market_id, verdict in results.items()
                if verdict is not None
            }
            return results

        headers = {"x-api-key": self._api_key}
        async with httpx.AsyncClient(timeout=self._timeout, headers=headers) as client:
            for sport, sport_candidates in grouped.items():
                live_events = await self._fetch_live_events(client, sport)
                for candidate in sport_candidates:
                    results[candidate.market_id] = self._candidate_is_live(candidate, live_events)
        self._last_verification_sources = {
            market_id: self.provider_name
            for market_id, verdict in results.items()
            if verdict is not None
        }
        return results

    def get_last_verification_sources(self) -> dict[str, str]:
        return dict(self._last_verification_sources)

    async def _fetch_live_events(self, client: httpx.AsyncClient, sport: str) -> list[LiveEvent]:
        template = _SPORTRADAR_ENDPOINTS[sport]
        url = template.format(access_level=self._access_level, language=self._language)
        response = await client.get(url)
        response.raise_for_status()
        payload_obj: object = response.json()
        return self._parse_live_events(sport, payload_obj)

    def _parse_live_events(self, sport: str, payload: Any) -> list[LiveEvent]:
        if not isinstance(payload, dict):
            return []
        payload_map = cast(dict[str, object], payload)

        entries: list[dict[str, Any]] = []
        for key in ("summaries", "schedules", "sport_events", "events"):
            raw_entries = payload_map.get(key)
            if isinstance(raw_entries, list):
                raw_entries_list = cast(list[object], raw_entries)
                for item_obj in raw_entries_list:
                    if isinstance(item_obj, dict):
                        entries.append(cast(dict[str, Any], item_obj))

        live_events: list[LiveEvent] = []
        for entry in entries:
            event = self._entry_to_live_event(sport, entry)
            if event is not None:
                live_events.append(event)
        return live_events

    def _entry_to_live_event(self, sport: str, entry: dict[str, Any]) -> LiveEvent | None:
        sport_event_obj: object = entry.get("sport_event")
        if isinstance(sport_event_obj, dict):
            sport_event = cast(dict[str, Any], sport_event_obj)
        else:
            sport_event = entry

        status_block_obj: object = entry.get("sport_event_status")
        if not isinstance(status_block_obj, dict):
            status_block_obj = sport_event.get("sport_event_status")
        if isinstance(status_block_obj, dict):
            status_block = cast(dict[str, Any], status_block_obj)
        else:
            status_block = {}

        status = self._lower_or_none(status_block.get("status"))
        match_status = self._lower_or_none(status_block.get("match_status"))
        if not self._status_is_live(status, match_status):
            return None

        competitors = sport_event.get("competitors")
        home_name, away_name = self._extract_competitors(competitors)
        if home_name is None or away_name is None:
            return None

        return LiveEvent(
            sport=sport,
            home_name=home_name,
            away_name=away_name,
            status=status,
            match_status=match_status,
        )

    def _candidate_is_live(self, candidate: LiveBetCandidate, live_events: list[LiveEvent]) -> bool:
        for live_event in live_events:
            if live_event.sport != candidate.sport.lower():
                continue
            if self._matchup_matches(candidate.home_team, candidate.away_team, live_event.home_name, live_event.away_name):
                return True
        return False

    @staticmethod
    def _status_is_live(status: str | None, match_status: str | None) -> bool:
        if status in _LIVE_STATUSES:
            return True
        if status in _NOT_LIVE_STATUSES:
            return False
        if match_status in _NOT_LIVE_STATUSES:
            return False
        return status is None and match_status is None or bool(match_status)

    @staticmethod
    def _extract_competitors(raw_competitors: Any) -> tuple[str | None, str | None]:
        if not isinstance(raw_competitors, list):
            return None, None
        competitors = cast(list[object], raw_competitors)

        home_name: str | None = None
        away_name: str | None = None
        fallback: list[str] = []
        for item_obj in competitors:
            if not isinstance(item_obj, dict):
                continue
            item = cast(dict[str, Any], item_obj)
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            fallback.append(name)
            qualifier = str(item.get("qualifier") or "").strip().lower()
            if qualifier == "home":
                home_name = name
            elif qualifier == "away":
                away_name = name

        if home_name and away_name:
            return home_name, away_name
        if len(fallback) >= 2:
            return fallback[0], fallback[1]
        return None, None

    @classmethod
    def _matchup_matches(
        cls,
        candidate_home: str,
        candidate_away: str,
        live_home: str,
        live_away: str,
    ) -> bool:
        return (
            cls._name_match_score(candidate_home, live_home) >= 0.6
            and cls._name_match_score(candidate_away, live_away) >= 0.6
        ) or (
            cls._name_match_score(candidate_home, live_away) >= 0.6
            and cls._name_match_score(candidate_away, live_home) >= 0.6
        )

    @classmethod
    def _name_match_score(cls, left: str, right: str) -> float:
        left_norm = cls._normalize_name(left)
        right_norm = cls._normalize_name(right)
        if not left_norm or not right_norm:
            return 0.0
        if left_norm == right_norm:
            return 1.0
        if left_norm in right_norm or right_norm in left_norm:
            return 0.95

        left_tokens = cls._tokenize_name(left_norm)
        right_tokens = cls._tokenize_name(right_norm)
        if not left_tokens or not right_tokens:
            return 0.0
        if left_tokens <= right_tokens or right_tokens <= left_tokens:
            return 0.9

        overlap = len(left_tokens & right_tokens)
        return overlap / max(1, min(len(left_tokens), len(right_tokens)))

    @staticmethod
    def _normalize_name(value: str) -> str:
        ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
        ascii_value = ascii_value.lower()
        ascii_value = re.sub(r"[^a-z0-9]+", " ", ascii_value)
        return re.sub(r"\s+", " ", ascii_value).strip()

    @staticmethod
    def _tokenize_name(value: str) -> set[str]:
        return {
            token
            for token in value.split()
            if len(token) > 1 and token not in _STOPWORDS
        }

    @staticmethod
    def _lower_or_none(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip().lower()
        return text or None
