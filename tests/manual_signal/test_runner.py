from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from src.db.models import MartingaleEventType
from src.enrichment.serp_client import SerpResult
from src.manual_signal.models import MarketLookupResult
from src.manual_signal.polymarket_link import PolymarketLinkMarket
from src.manual_signal.runner import ManualSignalRunner


class _RecordingBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self._subscribers: dict[str, list] = {}

    def publish(self, event_type: str, payload: dict | None = None) -> None:
        self.events.append((event_type, payload or {}))

    def subscribe(self, event_type: str, callback) -> None:
        self._subscribers.setdefault(event_type, []).append(callback)


class _StubGrokClient:
    async def get_latest_model(self) -> str:
        return "grok-latest"

    async def chat_complete_with_tools(self, model: str, messages: list[dict], tools: list[dict]) -> str:
        assert model == "grok-latest"
        assert tools
        return "WINNER: Team Home\nCONFIDENCE: 0.8\nREASONING: Better attack."


class _StubGeminiClient:
    async def complete_with_search(self, prompt: str) -> str:
        return "WINNER: Team Home\nCONFIDENCE: 0.65\nREASONING: Better form."

    async def complete(self, prompt: str) -> str:
        if "BASE_STAKE:" in prompt:
            return "\n".join(
                [
                    "BASE_STAKE: 10.0",
                    "MARTINGALE_STRATEGY: CLASSIC",
                    "MARTINGALE_STAKE: 15.0",
                    "STRATEGY_RATIONALE: Conservative sizing.",
                    "RISK_WARNING: NONE",
                ]
            )
        return "WINNER: Team Away\nCONFIDENCE: 0.55\nREASONING: Could be close."


class _LoopTrackingGeminiClient(_StubGeminiClient):
    def __init__(self) -> None:
        self.loop_ids: list[int] = []

    async def complete_with_search(self, prompt: str) -> str:
        self.loop_ids.append(id(asyncio.get_running_loop()))
        return await super().complete_with_search(prompt)

    async def complete(self, prompt: str) -> str:
        self.loop_ids.append(id(asyncio.get_running_loop()))
        return await super().complete(prompt)


class _StubSerpClient:
    async def search_news(self, query: str) -> list[SerpResult]:
        assert "prediction" in query
        return [
            SerpResult(
                title="News",
                snippet="Team Home confidence growing",
                source="news",
                link="https://example.com",
                published_date=None,
            )
        ]


class _StubDynamoReader:
    def get_account_balance_allowance(self) -> dict[str, float]:
        return {"account_balance": 1000.0}


class _StubMartingaleRepo:
    def get_active_session(self):
        return SimpleNamespace(session_id="sess-1", step=1)

    def get_events(self, session_id: str):
        assert session_id == "sess-1"
        return [
            SimpleNamespace(event_type=MartingaleEventType.SESSION_STARTED),
            SimpleNamespace(event_type=MartingaleEventType.STEP_ADVANCED),
            SimpleNamespace(event_type=MartingaleEventType.STEP_HELD),
        ]


class _StubMarketLookup:
    async def lookup(self, _match):
        return MarketLookupResult(
            market_id="mkt-1",
            market_question="Will Team Home beat Team Away?",
            market_type="binary",
            home_odds=0.72,
            away_odds=0.28,
            odds_filter="PASS",
            warning=None,
        )


class _FailingMarketLookup:
    async def lookup(self, _match):
        raise RuntimeError("lookup failed")


class _StubLinkResolver:
    async def resolve(self, _link: str) -> PolymarketLinkMarket:
        return PolymarketLinkMarket(
            input_link="https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06",
            slug="dota2-l1ga-pi-2026-04-06",
            market_id="1881444",
            question="Dota 2: L1ga Team vs Pipsqueak+4 - PREMIER SERIES Group B",
            home_team="L1ga Team",
            away_team="Pipsqueak+4",
            league="PREMIER SERIES Group B",
            period="3/3",
            is_live=True,
            closed=False,
            game_start_time=datetime(2026, 4, 6, 7, 0, tzinfo=timezone.utc),
            end_time=datetime(2026, 4, 6, 13, 0, tzinfo=timezone.utc),
        )


def _wait_runner_done(runner: ManualSignalRunner, timeout: float = 5.0) -> None:
    deadline = time.time() + timeout
    while runner._running and time.time() < deadline:
        time.sleep(0.05)


def test_runner_happy_path_publishes_all_stages() -> None:
    bus = _RecordingBus()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=_StubGrokClient(),
        gemini_client=_StubGeminiClient(),
        serp_client=_StubSerpClient(),
        iching_filter=None,
        dynamo_reader=_StubDynamoReader(),
        martingale_repo=_StubMartingaleRepo(),
    )

    asyncio.run(runner._run("Team Home vs Team Away / League"))

    event_types = [event_type for event_type, _ in bus.events]
    assert event_types.count("MANUAL_SIGNAL_SOURCE_DONE") == 3
    assert "MANUAL_SIGNAL_PREDICTION" in event_types
    assert "MANUAL_SIGNAL_ICHING" in event_types
    assert "MANUAL_SIGNAL_SIZING" in event_types
    assert "MANUAL_SIGNAL_COMPLETE" in event_types

    complete_payload = next(payload for event_type, payload in bus.events if event_type == "MANUAL_SIGNAL_COMPLETE")
    assert complete_payload["recommended_team"] == "Team Home"
    assert complete_payload["iching_verdict"] == "NO"


def test_runner_publishes_market_lookup_and_annotation() -> None:
    bus = _RecordingBus()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=_StubGrokClient(),
        gemini_client=_StubGeminiClient(),
        serp_client=_StubSerpClient(),
        iching_filter=None,
        dynamo_reader=_StubDynamoReader(),
        martingale_repo=_StubMartingaleRepo(),
        market_lookup=_StubMarketLookup(),
    )

    asyncio.run(runner._run("Team Home vs Team Away / League"))

    event_types = [event_type for event_type, _ in bus.events]
    assert "MANUAL_SIGNAL_MARKET_LOOKUP" in event_types

    prediction_payload = next(payload for event_type, payload in bus.events if event_type == "MANUAL_SIGNAL_PREDICTION")
    assert prediction_payload["polymarket_odds"] == 0.72
    assert prediction_payload["polymarket_odds_filter"] == "PASS"


def test_runner_continues_when_market_lookup_fails() -> None:
    bus = _RecordingBus()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=_StubGrokClient(),
        gemini_client=_StubGeminiClient(),
        serp_client=_StubSerpClient(),
        iching_filter=None,
        dynamo_reader=_StubDynamoReader(),
        martingale_repo=_StubMartingaleRepo(),
        market_lookup=_FailingMarketLookup(),
    )

    asyncio.run(runner._run("Team Home vs Team Away / League"))

    event_types = [event_type for event_type, _ in bus.events]
    assert "MANUAL_SIGNAL_COMPLETE" in event_types


def test_run_in_thread_publishes_started_and_resets_running_flag() -> None:
    """run_in_thread() must publish MANUAL_SIGNAL_STARTED synchronously and
    reset _running to False after the pipeline completes."""
    bus = _RecordingBus()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=_StubGrokClient(),
        gemini_client=_StubGeminiClient(),
        serp_client=_StubSerpClient(),
        iching_filter=None,
        dynamo_reader=_StubDynamoReader(),
        martingale_repo=_StubMartingaleRepo(),
    )

    runner.run_in_thread("Team Home vs Team Away / League")

    # MANUAL_SIGNAL_STARTED is published synchronously before thread launch
    assert any(et == "MANUAL_SIGNAL_STARTED" for et, _ in bus.events)
    started_payload = next(p for et, p in bus.events if et == "MANUAL_SIGNAL_STARTED")
    assert "Team Home vs Team Away / League" in started_payload["match_raw"]

    # Wait for the daemon thread to finish (up to 5s)
    _wait_runner_done(runner)

    assert not runner._running, "_running must be reset to False after pipeline completes"
    assert any(et == "MANUAL_SIGNAL_COMPLETE" for et, _ in bus.events)


def test_run_in_thread_ignores_concurrent_call_while_running() -> None:
    """A second call to run_in_thread() while the first is still running must be
    silently dropped — only one MANUAL_SIGNAL_STARTED event should appear."""

    class _SlowGrokClient:
        async def get_latest_model(self) -> str:
            await asyncio.sleep(0.3)
            return "grok-latest"

        async def chat_complete_with_tools(
            self, model: str, messages: list[dict], tools: list[dict]
        ) -> str:
            return "WINNER: Team Home\nCONFIDENCE: 0.8\nREASONING: ok."

    bus = _RecordingBus()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=_SlowGrokClient(),
        gemini_client=_StubGeminiClient(),
        serp_client=_StubSerpClient(),
        iching_filter=None,
        dynamo_reader=_StubDynamoReader(),
        martingale_repo=_StubMartingaleRepo(),
    )

    runner.run_in_thread("Team Home vs Team Away / League")
    assert runner._running, "_running should be True immediately after first call"

    # Second call while first is still running — must be dropped
    runner.run_in_thread("Team Home vs Team Away / League")

    started_events = [et for et, _ in bus.events if et == "MANUAL_SIGNAL_STARTED"]
    assert len(started_events) == 1, "Concurrent call must not emit a second MANUAL_SIGNAL_STARTED"

    # Clean up: wait for thread to finish
    _wait_runner_done(runner)


def test_runner_reports_input_error_for_invalid_format() -> None:
    bus = _RecordingBus()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=None,
        gemini_client=None,
        serp_client=None,
        iching_filter=None,
        dynamo_reader=None,
        martingale_repo=None,
    )

    asyncio.run(runner._run("Team Home vs Team Away"))

    assert any(event_type == "MANUAL_SIGNAL_ERROR" for event_type, _ in bus.events)


def test_run_in_thread_reuses_same_event_loop_across_runs() -> None:
    bus = _RecordingBus()
    gemini_client = _LoopTrackingGeminiClient()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=_StubGrokClient(),
        gemini_client=gemini_client,
        serp_client=_StubSerpClient(),
        iching_filter=None,
        dynamo_reader=_StubDynamoReader(),
        martingale_repo=_StubMartingaleRepo(),
    )

    runner.run_in_thread("Team Home vs Team Away / League")
    _wait_runner_done(runner)
    runner.run_in_thread("Team Home vs Team Away / League")
    _wait_runner_done(runner)

    assert len(gemini_client.loop_ids) > 0
    assert len(set(gemini_client.loop_ids)) == 1


def test_runner_accepts_polymarket_link_input() -> None:
    bus = _RecordingBus()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=_StubGrokClient(),
        gemini_client=_StubGeminiClient(),
        serp_client=_StubSerpClient(),
        iching_filter=None,
        dynamo_reader=_StubDynamoReader(),
        martingale_repo=_StubMartingaleRepo(),
        link_resolver=_StubLinkResolver(),
    )

    asyncio.run(runner._run("https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06"))

    event_types = [event_type for event_type, _ in bus.events]
    assert "MANUAL_SIGNAL_COMPLETE" in event_types
