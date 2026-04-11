from __future__ import annotations

import asyncio
from dataclasses import asdict
import re
import threading
from typing import Any, Protocol

from src.iching.weighted_agents.aggregator import WeightedAggregator
from src.iching.weighted_agents.models import MatchInput, SourceResult
from src.iching.weighted_agents.sources import (
    GeminiSignalSource,
    GrokSignalSource,
    SerpSignalSource,
)


class _EventBusLike(Protocol):
    def publish(self, event_type: str, payload: Any = None) -> None: ...


class WeightedAgentsRunner:
    """Run Grok/Gemini/Serp weighted prediction in a background thread."""

    def __init__(
        self,
        *,
        bus: _EventBusLike,
        grok_client: Any | None,
        gemini_client: Any | None,
        serp_client: Any | None,
        pytrends_adapter: Any | None = None,
    ) -> None:
        self._bus = bus
        self._grok_source = GrokSignalSource(grok_client, weight=0.60)
        self._gemini_source = GeminiSignalSource(gemini_client, weight=0.20)
        self._serp_source = SerpSignalSource(
            serp_client,
            gemini_client,
            pytrends_adapter,
            weight=0.20,
        )
        self._aggregator = WeightedAggregator()
        self._lock = threading.Lock()
        self._running = False

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def run_in_thread(self, home_team: str, away_team: str, league: str = "") -> bool:
        """Start non-blocking weighted run.

        Returns False when a previous run is still executing.
        """
        with self._lock:
            if self._running:
                return False
            self._running = True

        thread = threading.Thread(
            target=self._run_sync,
            args=(home_team, away_team, league),
            daemon=True,
            name="weighted-agents-runner",
        )
        thread.start()
        return True

    def _run_sync(self, home_team: str, away_team: str, league: str) -> None:
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self._run(home_team, away_team, league))
        except Exception as exc:
            self._bus.publish("IQ_WA_ERROR", {"error": _format_exception(exc)})
        finally:
            try:
                if not loop.is_closed():
                    loop.close()
            finally:
                with self._lock:
                    self._running = False

    async def _run(self, home_team: str, away_team: str, league: str) -> None:
        self._bus.publish("IQ_WA_STARTED", {})
        try:
            match = _build_match_input(home_team=home_team, away_team=away_team, league=league)
            sources = await self._run_sources(match)
            if not sources or all(result.error for result in sources):
                self._bus.publish("IQ_WA_ERROR", {"error": "All weighted-agent sources failed"})
                return

            prediction = self._aggregator.aggregate(sources)
            if prediction.recommended_team == "NO_DATA":
                self._bus.publish("IQ_WA_ERROR", {"error": "Weighted aggregation produced no decision"})
                return

            self._bus.publish("IQ_WA_PREDICTION", asdict(prediction))
        except Exception as exc:
            self._bus.publish("IQ_WA_ERROR", {"error": _format_exception(exc)})

    async def _run_sources(self, match: MatchInput) -> list[SourceResult]:
        tasks = [
            self._run_source_safe(self._grok_source, match),
            self._run_source_safe(self._gemini_source, match),
            self._run_source_safe(self._serp_source, match),
        ]
        return list(await asyncio.gather(*tasks))

    async def _run_source_safe(self, source: Any, match: MatchInput) -> SourceResult:
        try:
            result = await source.predict(match)
        except Exception as exc:
            result = SourceResult(
                source=_source_alias(source),
                weight=float(getattr(source, "weight", 0.0) or 0.0),
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error=_format_exception(exc),
            )

        self._bus.publish("IQ_WA_SOURCE_DONE", asdict(result))
        return result


def _build_match_input(*, home_team: str, away_team: str, league: str) -> MatchInput:
    home = str(home_team or "").strip()
    away = str(away_team or "").strip()
    if not home or not away:
        raise ValueError("Missing home/away team")

    normalized_league = str(league or "").strip() or "Unknown League"
    raw = f"{home} vs {away} / {normalized_league}"
    slug = _slugify(raw)

    return MatchInput(
        raw=raw,
        home_team=home,
        away_team=away,
        league=normalized_league,
        slug=slug,
    )


def _slugify(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", str(value or "")).strip("-").lower()
    return slug or "weighted-agents"


def _source_alias(source: Any) -> str:
    name = type(source).__name__.lower()
    if "grok" in name:
        return "grok"
    if "gemini" in name:
        return "gemini"
    if "serp" in name:
        return "serp"
    return name.replace("signalsource", "")


def _format_exception(exc: BaseException) -> str:
    text = str(exc).strip()
    prefix = type(exc).__name__
    return f"{prefix}: {text}" if text else prefix
