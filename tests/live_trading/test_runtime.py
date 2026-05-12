from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import settings
from src.db.models import RiskProfileConfig
from src.events.schemas import EnrichedSignalEvent, ExecutionResultEvent, MarketCandidateEvent
from src.execution.nash_equilibrium import NashPolicyAssignment
from src.execution.trade_executor import ExecutionQuote
from src.gui.event_bus import AppEventBus
from src.enrichment.provider_circuit import ProviderCircuitBreaker

_DEFAULT_GAME_START = object()


@pytest.fixture(autouse=True)
def _default_live_runtime_settings(monkeypatch):
    monkeypatch.setattr(settings, "sports_start_window_hours", 1.0)
    monkeypatch.setattr(settings, "sports_max_elapsed_fraction", 1.0 / 3)
    monkeypatch.setattr(settings, "sports_max_horizon_hours", 24 * 365)
    monkeypatch.setattr(settings, "sports_require_game_start_time", True)
    monkeypatch.setattr(settings, "sports_max_event_duration_hours", 12.0)
    monkeypatch.setattr(settings, "maker_repost_timeout_sec", 60)
    monkeypatch.setattr(settings, "maker_reprice_ticks", 2)
    monkeypatch.setattr(settings, "skip_new_enrichment_when_open_orders", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 5)


def _candidate(
    market_id: str = "mkt-001",
    *,
    game_start_time: datetime | None | object = _DEFAULT_GAME_START,
) -> MarketCandidateEvent:
    now = datetime.now(timezone.utc)
    resolved_game_start_time = (
        now + timedelta(minutes=30) if game_start_time is _DEFAULT_GAME_START else game_start_time
    )
    resolve_time = (
        resolved_game_start_time + timedelta(hours=2)
        if isinstance(resolved_game_start_time, datetime)
        else now + timedelta(hours=2)
    )
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.01,
        liquidity=50_000.0,
        volume=100_000.0,
        resolve_time=resolve_time,
        implied_prob_yes=0.55,
        game_start_time=resolved_game_start_time if isinstance(resolved_game_start_time, datetime) else None,
    )


def _candidate_with_probability(
    market_id: str,
    implied_prob_yes: float,
    *,
    liquidity: float = 50_000.0,
    game_start_time: datetime | None | object = _DEFAULT_GAME_START,
) -> MarketCandidateEvent:
    now = datetime.now(timezone.utc)
    resolved_game_start_time = (
        now + timedelta(minutes=30) if game_start_time is _DEFAULT_GAME_START else game_start_time
    )
    resolve_time = (
        resolved_game_start_time + timedelta(hours=2)
        if isinstance(resolved_game_start_time, datetime)
        else now + timedelta(hours=2)
    )
    return MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.01,
        liquidity=liquidity,
        volume=100_000.0,
        resolve_time=resolve_time,
        implied_prob_yes=implied_prob_yes,
        game_start_time=resolved_game_start_time if isinstance(resolved_game_start_time, datetime) else None,
    )


def _enriched(market_id: str = "mkt-001") -> EnrichedSignalEvent:
    return EnrichedSignalEvent(
        market_id=market_id,
        enrichment_status="success",
        agreement_ratio=0.82,
        confidence_score=0.79,
        predicted_yes_probability=0.67,
        source_quality=0.88,
    )


class _FakeMarketClient:
    def __init__(self, markets: list[MarketCandidateEvent]) -> None:
        self._markets = markets

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        return list(self._markets)


class _FakeEnrichmentService:
    def __init__(self, *, signal: EnrichedSignalEvent | None = None) -> None:
        self._signal = signal

    async def enrich_only(self, event: MarketCandidateEvent, call_source: str = "unspecified") -> EnrichedSignalEvent:
        return self._signal or _enriched(event.market_id)


class _FakeQuoteResolver:
    def __init__(self, quote: ExecutionQuote | None = None) -> None:
        self._quote = quote

    async def resolve(self, decision: object) -> ExecutionQuote:
        _ = decision
        return self._quote or ExecutionQuote(token_id="token-yes", price=0.60)


class _FakeDynamoReader:
    def __init__(self, balance: float = 500.0, positions: int = 0) -> None:
        self._balance = balance
        self._positions = positions

    def get_open_positions(self) -> list[dict]:
        return [{"market_id": f"existing-{i}"} for i in range(self._positions)]

    def get_account_balance_allowance(self) -> dict:
        return {"account_balance": self._balance}


class _FakeIChingFilter:
    def __init__(self, approved: bool) -> None:
        self._approved = approved
        self.calls: list[str] = []

    async def check_candidate(self, market_id: str) -> bool:
        self.calls.append(market_id)
        return self._approved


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


def _nash_skip_assignment(reason: str = "nash_contrarian_budget_exhausted") -> NashPolicyAssignment:
    return NashPolicyAssignment(
        action="SKIP",
        execution_role=None,
        execution_order_type=None,
        market_category="sports",
        target_maker_ratio=0.65,
        observed_maker_ratio=0.80,
        observed_taker_ratio=0.20,
        observed_contrarian_ratio=0.40,
        contrarian=True,
        crowd_regime="neutral",
        reason=reason,
    )


def _nash_enter_taker_assignment() -> NashPolicyAssignment:
    return NashPolicyAssignment(
        action="ENTER",
        execution_role="TAKER",
        execution_order_type="FAK",
        market_category="sports",
        target_maker_ratio=0.65,
        observed_maker_ratio=0.70,
        observed_taker_ratio=0.30,
        observed_contrarian_ratio=0.20,
        contrarian=False,
        crowd_regime="neutral",
        reason="nash role=TAKER",
    )


def test_run_cycle_places_order_when_decision_is_enter(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    live_statuses: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))
    bus.subscribe("LIVE_STATUS", lambda payload: live_statuses.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
            fill_price=0.60,
            fill_size=10.0,
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    trade_executor.execute_enter.assert_called_once()
    assert any(event.get("phase") == "EXECUTED" for event in live_events)
    assert any(event.get("success") is True for event in live_events)
    assert any(event.get("confidence_score") == 0.79 for event in live_events)
    assert any(event.get("effective_yes_probability") is not None for event in live_events)
    assert any(event.get("agreement_ratio") == 0.82 for event in live_events)
    assert any(event.get("source_quality") == 0.88 for event in live_events)
    assert any(event.get("scan_state") == "SCANNING" for event in live_statuses)
    assert any(event.get("scan_state") == "IDLE" for event in live_statuses)


@pytest.mark.asyncio
async def test_runtime_start_inside_async_context_uses_current_loop(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)

    from src.live_trading.runtime import LiveTradingRuntime

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        poll_seconds=60.0,
    )
    observed_loop_ids: list[int] = []
    done = asyncio.Event()
    owner_loop = asyncio.get_running_loop()

    async def _run_cycle_once() -> None:
        observed_loop_ids.append(id(asyncio.get_running_loop()))
        runtime._request_runtime_stop()
        done.set()

    runtime.run_cycle = _run_cycle_once  # type: ignore[method-assign]

    runtime.start()
    runtime.set_scan_enabled(True)

    await asyncio.wait_for(done.wait(), timeout=1.0)
    await runtime.astop()

    assert runtime._thread is None
    assert observed_loop_ids == [id(owner_loop)]


def test_thread_runtime_uses_one_persistent_event_loop(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)

    from src.live_trading.runtime import LiveTradingRuntime

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        poll_seconds=0.01,
    )
    observed_loop_ids: list[int] = []
    done = threading.Event()

    async def _run_cycle_twice() -> None:
        observed_loop_ids.append(id(asyncio.get_running_loop()))
        if len(observed_loop_ids) >= 2:
            runtime._request_runtime_stop()
            done.set()

    runtime.run_cycle = _run_cycle_twice  # type: ignore[method-assign]

    runtime.start()
    runtime.set_scan_enabled(True)

    assert done.wait(timeout=2.0)
    runtime.stop()

    assert len(observed_loop_ids) >= 2
    assert len(set(observed_loop_ids)) == 1


def test_live_sizing_uses_quarter_kelly_above_low_balance(monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRADING_KELLY_FRACTION", "0.25")

    from src.live_trading.runtime import _live_sizing_profile_and_mode

    profile, sizing_mode = _live_sizing_profile_and_mode(_profile(), 20.0)

    assert sizing_mode == "kelly"
    assert profile.kelly_fraction == 0.25


def test_live_sizing_forces_one_usdc_below_low_balance() -> None:
    from src.events.schemas import TradeDecisionEvent
    from src.live_trading.runtime import _apply_live_position_size_policy

    decision = TradeDecisionEvent(
        market_id="mkt-low",
        action="ENTER",
        side="YES",
        stake_usdc=5.0,
        profile="aggressive",
        sizing_mode="percent",
        reasons=[],
    )

    adjusted = _apply_live_position_size_policy(decision, 19.99)

    assert adjusted.stake_usdc == 1.0
    assert adjusted.sizing_mode == "fixed_low_balance"
    assert any("live_low_balance_fixed_stake" in item for item in adjusted.reasons)


def test_run_cycle_applies_low_balance_fixed_stake(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-low-balance",
            success=True,
            order_id="ord-low",
            order_status="LIVE",
            fill_price=0.60,
            fill_size=1.0,
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=10.0),
        market_client=_FakeMarketClient([_candidate("mkt-low-balance")]),
        enrichment_service=_FakeEnrichmentService(signal=_enriched("mkt-low-balance")),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())

    decision = trade_executor.execute_enter.call_args.args[0]
    assert decision.stake_usdc == 1.0
    assert decision.sizing_mode == "fixed_low_balance"


def test_run_cycle_uplifts_low_balance_stake_to_market_minimum(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setenv("LIVE_LOW_BALANCE_MARKET_MIN_UPLIFT_MAX_USDC", "5.00")

    from src.live_trading.runtime import LiveTradingRuntime

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-low-balance-min",
            success=True,
            order_id="ord-low-min",
            order_status="LIVE",
            fill_price=0.79,
            fill_size=5.0,
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=10.0),
        market_client=_FakeMarketClient([_candidate("mkt-low-balance-min")]),
        enrichment_service=_FakeEnrichmentService(signal=_enriched("mkt-low-balance-min")),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(ExecutionQuote(token_id="token-yes", price=0.79, min_size=5.0)),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())

    decision = trade_executor.execute_enter.call_args.args[0]
    assert decision.stake_usdc == pytest.approx(3.95)
    assert decision.sizing_mode == "fixed_low_balance_market_min"
    assert any("live_low_balance_market_min_uplift" in item for item in decision.reasons)


def test_run_cycle_uplifts_low_balance_stake_to_clob_buy_notional_floor(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setenv("LIVE_LOW_BALANCE_FIXED_STAKE_USDC", "0.98")
    monkeypatch.setenv("LIVE_LOW_BALANCE_MARKET_MIN_UPLIFT_MAX_USDC", "5.00")

    from src.live_trading.runtime import LiveTradingRuntime

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-low-balance-notional",
            success=True,
            order_id="ord-low-notional",
            order_status="LIVE",
            fill_price=0.63,
            fill_size=1.0,
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=10.0),
        market_client=_FakeMarketClient([_candidate("mkt-low-balance-notional")]),
        enrichment_service=_FakeEnrichmentService(signal=_enriched("mkt-low-balance-notional")),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(ExecutionQuote(token_id="token-yes", price=0.63)),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())

    decision = trade_executor.execute_enter.call_args.args[0]
    assert decision.stake_usdc == pytest.approx(1.00)
    assert decision.sizing_mode == "fixed_low_balance_market_min"
    assert any("live_low_balance_market_min_uplift" in item for item in decision.reasons)


def test_run_cycle_skips_when_signal_fails(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock()

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([_candidate()]),
        enrichment_service=_FakeEnrichmentService(
            signal=EnrichedSignalEvent(
                market_id="mkt-001",
                enrichment_status="error",
                agreement_ratio=None,
                confidence_score=None,
                source_quality=None,
            )
        ),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    trade_executor.execute_enter.assert_not_called()
    assert any(event.get("phase") == "SKIP" for event in live_events)
    assert any(
        "enrichment failed: status=error" in " ".join(event.get("reasons", []))
        for event in live_events
    )


def test_resolve_live_phase_treats_canceled_no_repost_as_skip() -> None:
    from src.live_trading.runtime import _resolve_live_phase

    result = ExecutionResultEvent(
        market_id="mkt-001",
        success=False,
        order_status="CANCELED",
        error_message="maker timeout reached; order canceled but no safe repost price available",
    )

    assert _resolve_live_phase(result) == "SKIP"


def test_run_cycle_skips_enrichment_when_open_orders_reach_max_concurrent_limit(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_statuses: list[dict] = []
    bus.subscribe("LIVE_STATUS", lambda payload: live_statuses.append(payload))

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("mkt-001"))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock()

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0, positions=5),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    enrichment_service.enrich_only.assert_not_called()
    trade_executor.execute_enter.assert_not_called()
    assert any(payload.get("enrichment_paused_reason") == "active_open_orders" for payload in live_statuses)
    assert any(payload.get("grok_status") == "IDLE" for payload in live_statuses)
    assert any(payload.get("gemini_status") == "IDLE" for payload in live_statuses)


def test_run_cycle_allows_new_order_below_max_concurrent_limit(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)

    from src.live_trading.runtime import LiveTradingRuntime

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("mkt-001"))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
            fill_price=0.60,
            fill_size=10.0,
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=500.0, positions=4),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())

    enrichment_service.enrich_only.assert_awaited_once()
    trade_executor.execute_enter.assert_awaited_once()


def test_run_cycle_stops_after_filling_last_concurrent_order_slot(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)

    from src.live_trading.runtime import LiveTradingRuntime

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(side_effect=lambda event, **_: _enriched(event.market_id))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
            fill_price=0.60,
            fill_size=10.0,
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=500.0, positions=0),
        market_client=_FakeMarketClient([_candidate("mkt-001"), _candidate("mkt-002")]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        open_position_counter=lambda: 4,
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())

    enrichment_service.enrich_only.assert_awaited_once()
    trade_executor.execute_enter.assert_awaited_once()


def test_run_cycle_open_order_gate_disabled_keeps_existing_behavior(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "skip_new_enrichment_when_open_orders", False)

    from src.live_trading.runtime import LiveTradingRuntime

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("mkt-001"))
    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
            fill_price=0.60,
            fill_size=10.0,
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=500.0, positions=1),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())

    enrichment_service.enrich_only.assert_awaited_once()


def test_run_cycle_skips_untradable_candidate_window_before_enrichment(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("tradable"))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="tradable",
            success=True,
            order_id="ord-tradable",
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient(
            [
                _candidate_with_probability("untradable", 0.01, liquidity=200_000.0),
                _candidate_with_probability("tradable", 0.55, liquidity=100_000.0),
            ]
        ),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=1,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    enrichment_service.enrich_only.assert_called_once()
    enriched_candidate = enrichment_service.enrich_only.await_args.args[0]
    assert enriched_candidate.market_id == "tradable"
    trade_executor.execute_enter.assert_called_once()
    assert any(event.get("market_id") == "tradable" for event in live_events)


def test_run_cycle_filters_low_liquidity_before_countdown_enrichment(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "countdown_priority_enabled", True)
    monkeypatch.setattr(settings, "sports_start_window_hours", 2.0)
    monkeypatch.setattr(settings, "min_trade_liquidity", 10_000.0)

    from src.live_trading.runtime import LiveTradingRuntime

    now = datetime.now(timezone.utc)
    low_liquidity_imminent = _candidate_with_probability(
        "low-liq-imminent",
        0.55,
        liquidity=216.0,
        game_start_time=now + timedelta(minutes=5),
    )
    tradable_approaching = _candidate_with_probability(
        "tradable-approaching",
        0.55,
        liquidity=50_000.0,
        game_start_time=now + timedelta(minutes=45),
    )

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("tradable-approaching"))
    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="tradable-approaching",
            success=True,
            order_id="ord-tradable-approaching",
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([low_liquidity_imminent, tradable_approaching]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=1,
    )

    asyncio.run(runtime.run_cycle())

    enrichment_service.enrich_only.assert_called_once()
    enriched_candidate = enrichment_service.enrich_only.await_args.args[0]
    assert enriched_candidate.market_id == "tradable-approaching"
    trade_executor.execute_enter.assert_called_once()



def test_run_cycle_stops_scan_when_polymarket_region_is_geoblocked(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    live_statuses: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))
    bus.subscribe("LIVE_STATUS", lambda payload: live_statuses.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=False,
            error_message=(
                "PolyApiException[status_code=403, error_message={'error': "
                "'Trading restricted in your region, please refer to available regions. "
                "https://docs.polymarket.com/developers/CLOB/geoblock'}]"
            ),
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )
    runtime.set_scan_enabled(True)

    asyncio.run(runtime.run_cycle())
    bus.drain()

    assert runtime.is_scan_enabled() is False
    assert any(event.get("phase") == "ERROR" for event in live_events)
    assert any(
        payload.get("engine_state") == "ERROR" and payload.get("scan_state") == "STOPPED"
        for payload in live_statuses
    )


def test_run_cycle_maps_skipped_execution_to_skip_phase(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=False,
            order_status="SKIPPED",
            error_message="stake below minimum tradable size",
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    assert any(event.get("phase") == "SKIP" for event in live_events)
    assert not any(event.get("phase") == "ERROR" for event in live_events)
    assert runtime._execution_cooldown == {}


def test_run_cycle_keeps_known_clob_rejection_on_error_phase(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=False,
            error_message=(
                "CLOB order failed: PolyApiException[status_code=400, "
                "error_message={'error': 'invalid post-only order: order crosses book'}]"
            ),
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    assert any(event.get("phase") == "ERROR" for event in live_events)
    assert not any(event.get("phase") == "SKIP" for event in live_events)


def test_start_stop_lifecycle(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)

    from src.live_trading.runtime import LiveTradingRuntime

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        quote_resolver=_FakeQuoteResolver(),
        market_limit=1,
        poll_seconds=0.05,
    )

    assert not runtime.is_scan_enabled()
    runtime.start()
    runtime.set_scan_enabled(True)
    assert runtime.is_scan_enabled()
    runtime.stop()
    assert not runtime.is_scan_enabled()


def test_manual_scan_now_resets_provider_circuits_and_wakes_runtime(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)

    from src.live_trading.runtime import LiveTradingRuntime

    provider_circuit = ProviderCircuitBreaker(operator_ttl_sec=3600.0)
    provider_circuit.open("grok", kind="operator", reason="billing")
    provider_circuit.open("gemini", kind="operator", reason="billing")
    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        quote_resolver=_FakeQuoteResolver(),
        provider_circuit=provider_circuit,
    )

    result = runtime.trigger_scan_now()

    assert result["reset_providers"] == ["gemini", "grok"]
    assert result["wake_signal_sent"] is True
    assert runtime.is_scan_enabled() is True
    assert not provider_circuit.is_open("grok")
    assert not provider_circuit.is_open("gemini")


def test_manual_provider_reset_only_resets_requested_provider(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)

    from src.live_trading.runtime import LiveTradingRuntime

    provider_circuit = ProviderCircuitBreaker(operator_ttl_sec=3600.0)
    provider_circuit.open("grok", kind="operator", reason="billing")
    provider_circuit.open("gemini", kind="operator", reason="billing")
    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        quote_resolver=_FakeQuoteResolver(),
        provider_circuit=provider_circuit,
    )

    removed = runtime.reset_provider_circuit("grok")

    assert set(removed) == {"grok"}
    assert not provider_circuit.is_open("grok")
    assert provider_circuit.is_open("gemini")


def test_live_status_events_published(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_statuses: list[dict] = []
    bus.subscribe("LIVE_STATUS", lambda payload: live_statuses.append(payload))

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        quote_resolver=_FakeQuoteResolver(),
        market_limit=1,
        poll_seconds=0.05,
    )

    try:
        runtime.start()
        runtime.set_scan_enabled(True)
        time.sleep(0.2)
    finally:
        runtime.stop()

    bus.drain()
    assert any(payload.get("engine_state") == "RUNNING" for payload in live_statuses)
    assert any(payload.get("scan_state") == "SCANNING" for payload in live_statuses)
    assert any(payload.get("scan_state") == "IDLE" for payload in live_statuses)
    assert all("provider_circuits" in payload for payload in live_statuses if isinstance(payload, dict))


def test_run_cycle_blocks_enter_when_iching_filter_rejects(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", True)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock()
    iching_filter = _FakeIChingFilter(approved=False)

    runtime = LiveTradingRuntime(
        bus=bus,
        iching_filter=iching_filter,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    assert iching_filter.calls == ["mkt-001"]
    trade_executor.execute_enter.assert_not_called()
    assert any(event.get("phase") == "BLOCKED" for event in live_events)
    assert any(event.get("error_message") == "blocked by I-Ching filter" for event in live_events)


def test_run_cycle_filters_out_long_horizon_markets(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "sports_max_horizon_hours", 24)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    near_market = _candidate("near")
    far_market = _candidate("far")
    far_market.resolve_time = datetime.now(timezone.utc) + timedelta(hours=72)

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("near"))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="near",
            success=True,
            order_id="ord-near",
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([far_market, near_market]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    enrichment_service.enrich_only.assert_called_once()
    assert enrichment_service.enrich_only.await_args.args[0].market_id == "near"
    trade_executor.execute_enter.assert_called_once()
    assert all(event.get("market_id") != "far" for event in live_events)


def test_run_cycle_applies_start_window_hours_for_markets_with_game_start(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "sports_start_window_hours", 1.0)
    monkeypatch.setattr(settings, "sports_max_elapsed_fraction", 1.0 / 3)

    from src.live_trading.runtime import LiveTradingRuntime

    now = datetime.now(timezone.utc)
    market = _candidate("mkt-start-window", game_start_time=now + timedelta(hours=2))
    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("mkt-start-window"))
    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-start-window",
            success=True,
            order_id="ord-start-window",
            order_status="LIVE",
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([market]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    enrichment_service.enrich_only.assert_not_called()

    monkeypatch.setattr(settings, "sports_start_window_hours", 3.0)
    asyncio.run(runtime.run_cycle())
    enrichment_service.enrich_only.assert_called_once()


def test_run_cycle_rejects_missing_game_start_when_required(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "sports_start_window_hours", 0.5)
    monkeypatch.setattr(settings, "sports_max_horizon_hours", 3)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("mkt-fallback"))
    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-fallback",
            success=True,
            order_id="ord-fallback",
            order_status="LIVE",
        )
    )

    market = _candidate("mkt-fallback", game_start_time=None)
    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([market]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    enrichment_service.enrich_only.assert_not_called()
    trade_executor.execute_enter.assert_not_called()


def test_run_cycle_skips_when_take_profit_cancelling(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_statuses: list[dict] = []
    bus.subscribe("LIVE_STATUS", lambda payload: live_statuses.append(payload))

    market_client = MagicMock()
    market_client.fetch_sports_markets = AsyncMock(return_value=[_candidate("mkt-001")])

    tp_cancelling = threading.Event()
    tp_cancelling.set()

    runtime = LiveTradingRuntime(
        bus=bus,
        tp_cancelling=tp_cancelling,
        dynamo_reader=_FakeDynamoReader(),
        market_client=market_client,
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    market_client.fetch_sports_markets.assert_not_called()
    assert any(status.get("scan_state") == "IDLE" for status in live_statuses)
    assert not any(status.get("scan_state") == "SCANNING" for status in live_statuses)


def test_classify_execution_failure_geoblock_variants() -> None:
    from src.live_trading.runtime import _classify_execution_failure

    result_restricted = ExecutionResultEvent(
        market_id="mkt-geo-1",
        success=False,
        error_message="Trading restricted in your region",
    )
    result_geoblock = ExecutionResultEvent(
        market_id="mkt-geo-2",
        success=False,
        error_message="request blocked by geoblock policy",
    )

    assert _classify_execution_failure(result_restricted) == ("account_circuit", "geoblocked")
    assert _classify_execution_failure(result_geoblock) == ("account_circuit", "geoblocked")


def test_classify_execution_failure_crosses_book_is_transient() -> None:
    from src.live_trading.runtime import _classify_execution_failure

    # The full CLOB error message as it appears in production logs
    full_msg = ExecutionResultEvent(
        market_id="mkt-cross-1",
        success=False,
        error_message=(
            "CLOB order failed: PolyApiException[status_code=400, "
            "error_message={'error': 'invalid post-only order: order crosses book'}]"
        ),
    )
    # Bare "crosses book" substring
    short_msg = ExecutionResultEvent(
        market_id="mkt-cross-2",
        success=False,
        error_message="order crosses book",
    )
    # "invalid post-only order" without "crosses book"
    post_only_msg = ExecutionResultEvent(
        market_id="mkt-cross-3",
        success=False,
        error_message="invalid post-only order: price too aggressive",
    )

    kind_full, _ = _classify_execution_failure(full_msg)
    kind_short, _ = _classify_execution_failure(short_msg)
    kind_post_only, _ = _classify_execution_failure(post_only_msg)

    assert kind_full == "transient"
    assert kind_short == "transient"
    assert kind_post_only == "transient"


def test_run_cycle_market_cooldown_prevents_enrichment_next_cycle(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("mkt-001"))

    class _MarketErrorQuoteResolver:
        async def resolve(self, decision: object) -> ExecutionQuote:
            _ = decision
            raise RuntimeError("Market missing clobTokenIds.")

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock()

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_MarketErrorQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        execution_market_cooldown_ttl_sec=300.0,
        execution_transient_cooldown_ttl_sec=60.0,
    )

    asyncio.run(runtime.run_cycle())
    asyncio.run(runtime.run_cycle())
    bus.drain()

    assert enrichment_service.enrich_only.await_count == 1
    assert "mkt-001" in runtime._execution_cooldown
    assert runtime._execution_cooldown["mkt-001"].reason == "market_unavailable"
    assert any(
        event.get("phase") == "SKIP" and "execution cooldown active" in str(event.get("summary", ""))
        for event in live_events
    )


def test_run_cycle_transient_cooldown_expires_then_retries(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    enrichment_service = MagicMock()
    enrichment_service.enrich_only = AsyncMock(return_value=_enriched("mkt-001"))

    class _TransientErrorQuoteResolver:
        async def resolve(self, decision: object) -> ExecutionQuote:
            _ = decision
            raise RuntimeError("Unable to determine maker-safe executable price (best bid missing).")

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=enrichment_service,
        trade_executor=trade_executor,
        quote_resolver=_TransientErrorQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        execution_market_cooldown_ttl_sec=300.0,
        execution_transient_cooldown_ttl_sec=0.01,
    )

    asyncio.run(runtime.run_cycle())
    assert enrichment_service.enrich_only.await_count == 1
    assert runtime._execution_cooldown["mkt-001"].reason == "transient_execution_error"

    asyncio.run(runtime.run_cycle())
    assert enrichment_service.enrich_only.await_count == 1

    runtime._quote_resolver = _FakeQuoteResolver()
    time.sleep(0.03)
    asyncio.run(runtime.run_cycle())

    assert enrichment_service.enrich_only.await_count == 2
    trade_executor.execute_enter.assert_called_once()


def test_nash_is_not_called_when_iching_vetoes_candidate(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", True)

    from src.live_trading.runtime import LiveTradingRuntime

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(execute_enter=AsyncMock()),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )
    runtime._iching_filter = _FakeIChingFilter(approved=False)
    runtime._nash_policy.assign = MagicMock(return_value=_nash_skip_assignment())

    asyncio.run(runtime.run_cycle())

    runtime._nash_policy.assign.assert_not_called()
    assert runtime._nash_state.snapshot("sports").total_count == 0


def test_live_runtime_publishes_skip_event_when_nash_skips(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=MagicMock(execute_enter=AsyncMock()),
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )
    runtime._nash_policy.assign = MagicMock(return_value=_nash_skip_assignment())

    asyncio.run(runtime.run_cycle())
    bus.drain()

    assert any(event.get("phase") == "SKIP" for event in live_events)
    assert any(event.get("action") == "SKIP" for event in live_events)
    assert any(event.get("nash_reason") == "nash_contrarian_budget_exhausted" for event in live_events)
    assert any(event.get("nash_target_maker_ratio") == pytest.approx(0.65) for event in live_events)


def test_live_runtime_records_nash_assignment_after_failed_execution_attempt(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=False,
            error_message="simulated failure",
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )
    runtime._nash_policy.assign = MagicMock(return_value=_nash_enter_taker_assignment())

    asyncio.run(runtime.run_cycle())

    snapshot = runtime._nash_state.snapshot("sports")
    assert snapshot.total_count == 1


def test_live_runtime_records_actual_role_when_taker_falls_back_to_maker(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)

    from src.live_trading.runtime import LiveTradingRuntime

    class _FallbackQuoteResolver:
        async def resolve(self, decision: object) -> ExecutionQuote:
            _ = decision
            return ExecutionQuote(
                token_id="token-yes",
                price=0.60,
                execution_role="MAKER",
                order_type="GTC",
                post_only=True,
                price_source="nash_taker_fallback_best_bid",
            )

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FallbackQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )
    runtime._nash_policy.assign = MagicMock(return_value=_nash_enter_taker_assignment())

    asyncio.run(runtime.run_cycle())

    snapshot = runtime._nash_state.snapshot("sports")
    assert snapshot.total_count == 1
    assert snapshot.maker_count == 1
    assert snapshot.taker_count == 0


def test_live_runtime_blocks_execution_when_ledger_entry_fails_with_information_gate_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "information_ledger_enabled", True)
    monkeypatch.setattr(settings, "information_ledger_path", "runtime/test-ledger.sqlite3")
    monkeypatch.setattr(settings, "information_gate_enabled", True)
    monkeypatch.setattr(settings, "information_min_kl_bits", 0.0)
    monkeypatch.setattr(settings, "information_max_kl_bits", 10.0)
    monkeypatch.setattr(settings, "information_min_entropy_bits", 0.0)
    monkeypatch.setattr(settings, "information_max_entropy_bits", 1.0)
    monkeypatch.setattr(settings, "information_require_ev_positive", True)

    from src.live_trading import runtime as runtime_module
    from src.live_trading.runtime import LiveTradingRuntime

    class _FailingLedger:
        def __init__(self, db_path: str) -> None:
            _ = db_path

        def record_entry_decision(self, candidate: object, signal: object, decision: object) -> str:
            _ = (candidate, signal, decision)
            raise RuntimeError("ledger down")

        def record_execution_result(self, decision: object, result: object, quote: object | None = None) -> None:
            _ = (decision, result, quote)

    class _NoopReconciler:
        def __init__(self, ledger: object, interval_sec: int = 300, max_records_per_cycle: int = 100) -> None:
            _ = (ledger, interval_sec, max_records_per_cycle)

        async def run(self) -> None:
            return None

        def request_stop(self) -> None:
            return None

    monkeypatch.setattr(runtime_module, "InformationTradeLedger", _FailingLedger)
    monkeypatch.setattr(runtime_module, "InformationSettlementReconciler", _NoopReconciler)

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        dynamo_reader=_FakeDynamoReader(balance=500.0),
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    trade_executor.execute_enter.assert_not_called()
    assert any(event.get("summary") == "information_ledger_entry_failed" for event in live_events)


# ---------------------------------------------------------------------------
# Tests for db_position_count / open_position_counter gate fix
# ---------------------------------------------------------------------------


def test_skip_gate_does_not_fire_when_only_clob_orders_are_open(monkeypatch) -> None:
    """Unfilled CLOB maker orders must NOT block scanning (only DB positions count)."""
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "skip_new_enrichment_when_open_orders", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 5)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_events: list[dict] = []
    bus.subscribe("LIVE_SIGNAL_EVENT", lambda payload: live_events.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
        )
    )

    runtime = LiveTradingRuntime(
        bus=bus,
        # DynamoDB reports 0 filled positions
        dynamo_reader=_FakeDynamoReader(balance=500.0, positions=0),
        # CLOB reports 5 unfilled maker orders (would have blocked scanning before fix)
        open_position_counter=lambda: 5,
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    # Cycle must proceed and execute, NOT be blocked by unfilled CLOB orders
    trade_executor.execute_enter.assert_called_once()
    assert any(event.get("phase") == "EXECUTED" for event in live_events)


def test_skip_gate_fires_when_db_positions_reach_limit(monkeypatch) -> None:
    """Gate must still fire when DB-tracked filled positions reach max_concurrent_live_orders."""
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "skip_new_enrichment_when_open_orders", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 5)

    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    live_statuses: list[dict] = []
    bus.subscribe("LIVE_STATUS", lambda payload: live_statuses.append(payload))

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock()

    runtime = LiveTradingRuntime(
        bus=bus,
        # DynamoDB reports 5 filled positions — at the limit
        dynamo_reader=_FakeDynamoReader(balance=500.0, positions=5),
        open_position_counter=lambda: 0,
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())
    bus.drain()

    # Enrichment and execution must be skipped entirely
    trade_executor.execute_enter.assert_not_called()
    assert any(
        event.get("enrichment_paused_reason") == "active_open_orders"
        for event in live_statuses
    )


def test_skip_gate_uses_db_count_not_clob_count_for_threshold(monkeypatch) -> None:
    """db_position_count=3 + clob_count=5 → gate does NOT fire (db < limit=5)."""
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "iching_filter_enabled", False)
    monkeypatch.setattr(settings, "skip_new_enrichment_when_open_orders", True)
    monkeypatch.setattr(settings, "max_concurrent_live_orders", 5)

    from src.live_trading.runtime import LiveTradingRuntime

    trade_executor = MagicMock()
    trade_executor.execute_enter = AsyncMock(
        return_value=ExecutionResultEvent(
            market_id="mkt-001",
            success=True,
            order_id="ord-001",
            order_status="LIVE",
        )
    )

    runtime = LiveTradingRuntime(
        bus=AppEventBus(),
        dynamo_reader=_FakeDynamoReader(balance=500.0, positions=3),
        open_position_counter=lambda: 5,
        market_client=_FakeMarketClient([_candidate("mkt-001")]),
        enrichment_service=_FakeEnrichmentService(),
        trade_executor=trade_executor,
        quote_resolver=_FakeQuoteResolver(),
        profile_loader=lambda _name: _profile(),
        market_limit=5,
    )

    asyncio.run(runtime.run_cycle())

    # db_position_count=3 < limit=5 → scanning proceeds
    trade_executor.execute_enter.assert_called_once()

