from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from moto import mock_aws
import pytest

from src.config import settings
from src.db.engine import ensure_tables_exist
from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent
from src.execution.nash_equilibrium import NashPolicyAssignment
from src.execution.trade_executor import ExecutionQuote
from src.gui.event_bus import AppEventBus
from src.paper_trading.repository import PaperRepository
from src.paper_trading.runtime import PaperTradingRuntime
from src.paper_trading.session import PaperSessionManager


@pytest.fixture(autouse=True)
def _stable_runtime_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep tests deterministic: no real I-Ching API calls unless a test
    # explicitly enables the feature.
    monkeypatch.setattr(settings, "paper_mode", True)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "signal_api_lock_enabled", False)


class _FakeMarketClient:
    def __init__(self, markets: list[MarketCandidateEvent]) -> None:
        self._markets = markets

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        return list(self._markets)


class _FakeEnrichmentService:
    async def process(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        return EnrichedSignalEvent(
            market_id=event.market_id,
            enrichment_status="success",
            agreement_ratio=0.82,
            confidence_score=0.79,
            predicted_yes_probability=0.67,
            source_quality=0.88,
        )


class _FakeQuoteResolver:
    async def resolve(self, decision: object) -> ExecutionQuote:
        _ = decision
        return ExecutionQuote(token_id="token-yes", price=0.50)


class _FakeIChingFilter:
    def __init__(self, verdicts: dict[str, bool]) -> None:
        self._verdicts = verdicts

    async def check_candidate(self, market_id: str) -> bool:
        return bool(self._verdicts.get(market_id, False))


def _profile() -> RiskProfileConfig:
    return RiskProfileConfig(
        name="aggressive",
        max_loss_day_pct=10.0,
        max_stake_trade_pct=30.0,
        max_open_positions=15,
        kelly_fraction=0.75,
        kelly_cap_pct=10.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=8,
        martingale_max_exposure_pct=20.0,
    )


def _candidate(market_id: str, liquidity: float = 50_000.0) -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"condition-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.01,
        liquidity=liquidity,
        volume=100_000.0,
        resolve_time=datetime(2026, 12, 31, tzinfo=timezone.utc),
        implied_prob_yes=0.55,
    )


@mock_aws
def test_runtime_cycle_creates_paper_position(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    monkeypatch.setenv("BAYESIAN_UPDATING_ENABLED", "true")
    ensure_tables_exist(prefix="test-bot")
    repository = PaperRepository(prefix="test-bot")
    session_manager = PaperSessionManager(repository=repository)
    session_manager.load_or_create()

    bus = AppEventBus()
    logs: list[dict] = []
    statuses: list[dict] = []
    signal_events: list[dict] = []
    bus.subscribe("PAPER_LOG_LINE", lambda payload: logs.append(payload))
    bus.subscribe("PAPER_STATUS", lambda payload: statuses.append(payload))
    bus.subscribe("PAPER_SIGNAL_EVENT", lambda payload: signal_events.append(payload))

    runtime = PaperTradingRuntime(
        bus=bus,
        repository=repository,
        session_manager=session_manager,
        market_client=_FakeMarketClient([_candidate("mkt-1")]),
        enrichment_service=_FakeEnrichmentService(),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=3,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    open_positions = repository.list_open_positions()
    assert len(open_positions) == 1
    assert open_positions[0].market_id == "mkt-1"
    assert any(item["scope"] == "scan" and item["state"] == "SCANNING" for item in statuses)
    assert any(item["scope"] == "scan" and item["state"] == "IDLE" for item in statuses)
    assert any("paper trade entered market=mkt-1" in item["message"] for item in logs)
    assert any(event.get("effective_yes_probability") is not None for event in signal_events)
    event = signal_events[-1]
    assert event["predicted_yes_probability"] == pytest.approx(0.67)
    assert event["base_predicted_yes_probability"] == pytest.approx(0.67)
    assert event["effective_yes_probability"] is not None
    assert event["bayesian_prior_yes_probability"] == pytest.approx(0.55)
    assert event["bayesian_posterior_yes_probability"] is not None
    assert event["bayesian_likelihood_ratio"] is not None
    assert event["bayesian_adjusted_likelihood_ratio"] is not None
    assert event["bayesian_reliability"] is not None
    assert event["bayesian_update_count"] == 1
    assert event["bayesian_evidence_hash"] is not None
    assert event["bayesian_duplicate_evidence"] is False
    assert event["bayesian_posterior_capped"] is False


@mock_aws
def test_runtime_cycle_skips_market_with_existing_open_position(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    ensure_tables_exist(prefix="test-bot")
    repository = PaperRepository(prefix="test-bot")
    session_manager = PaperSessionManager(repository=repository)
    session_manager.load_or_create()

    bus = AppEventBus()
    runtime = PaperTradingRuntime(
        bus=bus,
        repository=repository,
        session_manager=session_manager,
        market_client=_FakeMarketClient([_candidate("mkt-1"), _candidate("mkt-2", liquidity=40_000.0)]),
        enrichment_service=_FakeEnrichmentService(),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=3,
    )

    asyncio.run(runtime.run_cycle())
    asyncio.run(runtime.run_cycle())
    bus.drain()

    open_positions = repository.list_open_positions()
    market_ids = sorted(position.market_id for position in open_positions)
    assert market_ids == ["mkt-1", "mkt-2"]


@mock_aws
def test_runtime_cycle_uses_iching_filter_and_skips_no(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    monkeypatch.setattr(settings, "iching_filter_enabled", True)

    ensure_tables_exist(prefix="test-bot")
    repository = PaperRepository(prefix="test-bot")
    session_manager = PaperSessionManager(repository=repository)
    session_manager.load_or_create()

    bus = AppEventBus()
    logs: list[dict] = []
    bus.subscribe("PAPER_LOG_LINE", lambda payload: logs.append(payload))

    runtime = PaperTradingRuntime(
        bus=bus,
        repository=repository,
        session_manager=session_manager,
        market_client=_FakeMarketClient([_candidate("mkt-1"), _candidate("mkt-2", liquidity=40_000.0)]),
        enrichment_service=_FakeEnrichmentService(),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=3,
    )
    runtime._iching_filter = _FakeIChingFilter({"mkt-1": False, "mkt-2": True})

    asyncio.run(runtime.run_cycle())
    bus.drain()

    open_positions = repository.list_open_positions()
    assert len(open_positions) == 1
    assert open_positions[0].market_id == "mkt-2"
    assert any("I-Ching filter: skip mkt-1 (verdict NO)" in item["message"] for item in logs)


@mock_aws
def test_runtime_cycle_stops_api_calls_after_first_open_position_when_lock_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 1)

    ensure_tables_exist(prefix="test-bot")
    repository = PaperRepository(prefix="test-bot")
    session_manager = PaperSessionManager(repository=repository)
    session_manager.load_or_create()

    class _CountingEnrichmentService:
        def __init__(self) -> None:
            self.calls = 0

        async def process(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
            self.calls += 1
            return EnrichedSignalEvent(
                market_id=event.market_id,
                enrichment_status="success",
                agreement_ratio=0.82,
                confidence_score=0.79,
                predicted_yes_probability=0.67,
                source_quality=0.88,
            )

    enrichment = _CountingEnrichmentService()

    runtime = PaperTradingRuntime(
        bus=AppEventBus(),
        repository=repository,
        session_manager=session_manager,
        market_client=_FakeMarketClient([_candidate("mkt-1"), _candidate("mkt-2")]),
        enrichment_service=enrichment,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    asyncio.run(runtime.run_cycle())

    assert enrichment.calls == 1
    open_positions = repository.list_open_positions()
    assert len(open_positions) == 1
    assert open_positions[0].market_id == "mkt-1"


@mock_aws
def test_runtime_cycle_fail_closed_when_iching_raises(monkeypatch) -> None:
    class _RaisingFilter:
        async def check_candidate(self, market_id: str) -> bool:
            if market_id == "mkt-1":
                raise TimeoutError("request timed out")
            return True

    monkeypatch.setattr(settings, "paper_mode", True)
    monkeypatch.setattr(settings, "iching_filter_enabled", True)

    ensure_tables_exist(prefix="test-bot")
    repository = PaperRepository(prefix="test-bot")
    session_manager = PaperSessionManager(repository=repository)
    session_manager.load_or_create()

    bus = AppEventBus()
    logs: list[dict] = []
    bus.subscribe("PAPER_LOG_LINE", lambda payload: logs.append(payload))

    runtime = PaperTradingRuntime(
        bus=bus,
        repository=repository,
        session_manager=session_manager,
        market_client=_FakeMarketClient([_candidate("mkt-1"), _candidate("mkt-2", liquidity=40_000.0)]),
        enrichment_service=_FakeEnrichmentService(),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=3,
    )
    runtime._iching_filter = _RaisingFilter()

    asyncio.run(runtime.run_cycle())
    bus.drain()

    open_positions = repository.list_open_positions()
    assert len(open_positions) == 1
    assert open_positions[0].market_id == "mkt-2"
    assert any("I-Ching filter error:" in item["message"] for item in logs)


@mock_aws
def test_runtime_publishes_paper_signal_event_when_nash_skips(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    ensure_tables_exist(prefix="test-bot")
    repository = PaperRepository(prefix="test-bot")
    session_manager = PaperSessionManager(repository=repository)
    session_manager.load_or_create()

    bus = AppEventBus()
    signal_events: list[dict] = []
    bus.subscribe("PAPER_SIGNAL_EVENT", lambda payload: signal_events.append(payload))

    runtime = PaperTradingRuntime(
        bus=bus,
        repository=repository,
        session_manager=session_manager,
        market_client=_FakeMarketClient([_candidate("mkt-1")]),
        enrichment_service=_FakeEnrichmentService(),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=3,
    )
    runtime._nash_policy.assign = (
        lambda **_kwargs: NashPolicyAssignment(
            action="SKIP",
            execution_role=None,
            execution_order_type=None,
            market_category="sports",
            target_maker_ratio=0.65,
            observed_maker_ratio=0.8,
            observed_taker_ratio=0.2,
            observed_contrarian_ratio=0.4,
            contrarian=True,
            crowd_regime="neutral",
            reason="nash_contrarian_budget_exhausted",
        )
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    open_positions = repository.list_open_positions()
    assert len(open_positions) == 0
    assert any(event.get("phase") == "SKIP" for event in signal_events)
    assert any(event.get("action") == "SKIP" for event in signal_events)
    assert any(event.get("nash_reason") == "nash_contrarian_budget_exhausted" for event in signal_events)
    assert any(event.get("nash_target_maker_ratio") == pytest.approx(0.65) for event in signal_events)
    assert any(event.get("nash_observed_maker_ratio") == pytest.approx(0.8) for event in signal_events)
    assert any(event.get("nash_observed_taker_ratio") == pytest.approx(0.2) for event in signal_events)
