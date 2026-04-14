from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Any

from src.iching.weighted_agents.models import MatchInput, SourceResult, WinnerPrediction
from src.iching.weighted_agents.runner import WeightedAgentsRunner


class _RecordingBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append((event_type, payload or {}))


class _StubSource:
    def __init__(self, name: str, weight: float, result: SourceResult | None = None, fail: Exception | None = None) -> None:
        self._name = name
        self.weight = weight
        self._result = result
        self._fail = fail

    async def predict(self, _match: MatchInput) -> SourceResult:
        if self._fail is not None:
            raise self._fail
        if self._result is None:
            return SourceResult(
                source=self._name,
                weight=self.weight,
                predicted_winner="Team Home",
                reasoning="ok",
                confidence=0.7,
                error=None,
            )
        return self._result


def _build_runner(bus: _RecordingBus) -> WeightedAgentsRunner:
    return WeightedAgentsRunner(
        bus=bus,
        grok_client=None,
        gemini_client=None,
        serp_client=None,
    )


def test_weighted_runner_publishes_started() -> None:
    bus = _RecordingBus()
    runner = _build_runner(bus)

    async def _run_sources(_match: MatchInput) -> list[SourceResult]:
        return [SourceResult("grok", 0.6, "Team Home", "ok", 0.8, None)]

    runner._run_sources = _run_sources  # type: ignore[method-assign]
    runner._aggregator.aggregate = lambda _sources: WinnerPrediction(  # type: ignore[method-assign]
        recommended_team="Team Home",
        weighted_score=0.8,
        sources_agreement="unanimous",
        sources=[SourceResult("grok", 0.6, "Team Home", "ok", 0.8, None)],
    )

    asyncio.run(runner._run("Team Home", "Team Away", "League"))

    assert bus.events
    assert bus.events[0][0] == "IQ_WA_STARTED"


def test_weighted_runner_source_done_emitted_per_source() -> None:
    bus = _RecordingBus()
    runner = _build_runner(bus)
    match = MatchInput(
        raw="Team Home vs Team Away / League",
        home_team="Team Home",
        away_team="Team Away",
        league="League",
        slug="team-home-vs-team-away-league",
    )

    runner._grok_source = _StubSource("grok", 0.6)  # type: ignore[assignment]
    runner._gemini_source = _StubSource("gemini", 0.2)  # type: ignore[assignment]
    runner._serp_source = _StubSource("serp", 0.2)  # type: ignore[assignment]

    results = asyncio.run(runner._run_sources(match))

    assert len(results) == 3
    source_done = [event for event in bus.events if event[0] == "IQ_WA_SOURCE_DONE"]
    assert len(source_done) == 3


def test_weighted_runner_aggregate_prediction_emitted() -> None:
    bus = _RecordingBus()
    runner = _build_runner(bus)

    async def _run_sources(_match: MatchInput) -> list[SourceResult]:
        return [SourceResult("grok", 0.6, "Team Home", "ok", 0.8, None)]

    expected_prediction = WinnerPrediction(
        recommended_team="Team Home",
        weighted_score=0.8,
        sources=[SourceResult("grok", 0.6, "Team Home", "ok", 0.8, None)],
        sources_agreement="unanimous",
    )
    runner._run_sources = _run_sources  # type: ignore[method-assign]
    runner._aggregator.aggregate = lambda _sources: expected_prediction  # type: ignore[method-assign]

    asyncio.run(runner._run("Team Home", "Team Away", "League"))

    prediction_events = [payload for event, payload in bus.events if event == "IQ_WA_PREDICTION"]
    assert len(prediction_events) == 1
    assert prediction_events[0] == asdict(expected_prediction)


def test_weighted_runner_source_exception_fail_soft() -> None:
    bus = _RecordingBus()
    runner = _build_runner(bus)

    runner._grok_source = _StubSource("grok", 0.6, fail=RuntimeError("grok timeout"))  # type: ignore[assignment]
    runner._gemini_source = _StubSource("gemini", 0.2)  # type: ignore[assignment]
    runner._serp_source = _StubSource("serp", 0.2)  # type: ignore[assignment]

    asyncio.run(runner._run("Team Home", "Team Away", "League"))

    source_done_payloads = [payload for event, payload in bus.events if event == "IQ_WA_SOURCE_DONE"]
    assert len(source_done_payloads) == 3
    assert any(payload.get("error") for payload in source_done_payloads)
    assert any(event == "IQ_WA_PREDICTION" for event, _ in bus.events)
    assert not any(event == "IQ_WA_ERROR" for event, _ in bus.events)


def test_weighted_runner_pipeline_exception_emits_error() -> None:
    bus = _RecordingBus()
    runner = _build_runner(bus)

    async def _run_sources_raise(_match: MatchInput) -> list[SourceResult]:
        raise RuntimeError("boom")

    runner._run_sources = _run_sources_raise  # type: ignore[method-assign]

    asyncio.run(runner._run("Team Home", "Team Away", "League"))

    error_events = [payload for event, payload in bus.events if event == "IQ_WA_ERROR"]
    assert len(error_events) == 1
    assert "RuntimeError: boom" in str(error_events[0].get("error"))
