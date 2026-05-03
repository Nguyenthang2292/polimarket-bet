from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.execution.market_close_executor import PositionCloseResult
from src.execution.position_take_profit.events_mixin import PositionTakeProfitEventsMixin
from src.execution.position_take_profit.models import (
    DEFAULT_TP_TIERS,
    FixedTierConfig,
    TokenRuntime,
    TrailingTierConfig,
)
from src.execution.wallet_position_provider import WalletPosition


class _FakeBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event: str, payload: dict[str, Any]) -> None:
        self.events.append((event, payload))


@dataclass
class _Harness(PositionTakeProfitEventsMixin):
    _event_bus: _FakeBus = field(default_factory=_FakeBus)
    _parsed_tiers: list = field(default_factory=lambda: list(DEFAULT_TP_TIERS))
    _tiers_active: bool = True
    _target_pct: float = 15.0
    _scan_enabled: bool = True
    _pending_queue: list = field(default_factory=list)
    _degraded_alert_count: int = 0
    _scheduler_round: int = 0

    def _tiers_have_override(self) -> bool:
        return self._tiers_active and bool(self._parsed_tiers)

    def _pending_runtime_count(self) -> int:
        return len(self._pending_queue)

    def _max_pending_age_seconds(self, _now: Any) -> float:
        return 0.0


def _pos(*, cost_usdc: float = 10.0, net_qty: float = 10.0) -> WalletPosition:
    return WalletPosition(
        token_id="tok",
        market_id="mkt",
        condition_id="cond",
        outcome="YES",
        question="Q?",
        net_qty=net_qty,
        total_buy_qty=net_qty,
        avg_entry_price=cost_usdc / net_qty,
        cost_usdc=cost_usdc,
        mark_price=0.0,
        best_bid=None,
        best_ask=None,
        quote_age_seconds=1.0,
        quote_is_stale=False,
    )


def _result(*, fill_price: float = 0.0, fill_size: float = 0.0) -> PositionCloseResult:
    return PositionCloseResult(
        token_id="tok",
        success=True,
        retry_count=0,
        fill_price=str(fill_price),
        fill_size=str(fill_size),
        error=None,
        idempotency_key="key-1",
        stale_quote_used=False,
    )


def test_cost_usdc_uses_original_cost_not_shrunken_position_cost() -> None:
    """After a partial close, position.cost_usdc shrinks. cost_usdc in event must use original."""
    harness = _Harness()
    runtime = TokenRuntime(
        token_id="tok",
        original_qty=10.0,
        original_cost_usdc=10.0,  # original: 10 shares @ $1 each = $10
        tier_index=1,
    )

    # Simulate partial close: position now only has 7 shares, cost_usdc shrunken to 7
    pos = _pos(cost_usdc=7.0, net_qty=7.0)
    result = _result(fill_price=0.0, fill_size=3.0)

    harness._publish_close_result(pos, result, runtime)

    _, payload = harness._event_bus.events[-1]
    # cost_usdc should be 3/10 * 10.0 = 3.0, NOT 3/10 * 7.0 = 2.1
    assert payload["cost_usdc"] == 3.0


def test_cost_usdc_uses_avg_entry_price_when_available() -> None:
    """When avg_entry_price is set, cost = fill_size * avg_entry_price."""
    harness = _Harness()
    runtime = TokenRuntime(
        token_id="tok",
        original_qty=10.0,
        original_cost_usdc=10.0,
    )

    pos = _pos(cost_usdc=10.0, net_qty=10.0)
    # avg_entry_price = 1.0, fill_size = 3 → cost = 3 * 1.0 = 3.0
    pos_with_entry = WalletPosition(
        token_id="tok",
        market_id="mkt",
        condition_id="cond",
        outcome="YES",
        question="Q?",
        net_qty=10.0,
        total_buy_qty=10.0,
        avg_entry_price=1.0,
        cost_usdc=10.0,
        mark_price=0.0,
        best_bid=None,
        best_ask=None,
        quote_age_seconds=1.0,
        quote_is_stale=False,
    )
    result = _result(fill_price=0.0, fill_size=3.0)

    harness._publish_close_result(pos_with_entry, result, runtime)

    _, payload = harness._event_bus.events[-1]
    assert payload["cost_usdc"] == 3.0


def test_next_tier_at_pct_after_close_shows_next_fixed_tier() -> None:
    harness = _Harness()
    harness._parsed_tiers = [
        FixedTierConfig(at_pct=15.0, close_pct=30.0),
        FixedTierConfig(at_pct=30.0, close_pct=50.0),
        TrailingTierConfig(pullback_pct=10.0, floor_pct=40.0),
    ]
    runtime = TokenRuntime(token_id="tok", original_qty=10.0, tier_index=0)
    pos = _pos()
    result = _result(fill_size=3.0)

    harness._publish_close_result(pos, result, runtime)

    _, payload = harness._event_bus.events[-1]
    assert payload["next_tier_at_pct"] == 30.0


def test_next_tier_at_pct_shows_trailing_when_last_fixed_done() -> None:
    harness = _Harness()
    harness._parsed_tiers = [
        FixedTierConfig(at_pct=15.0, close_pct=30.0),
        FixedTierConfig(at_pct=30.0, close_pct=50.0),
        TrailingTierConfig(pullback_pct=10.0, floor_pct=40.0),
    ]
    runtime = TokenRuntime(token_id="tok", original_qty=10.0, tier_index=1)
    pos = _pos()
    result = _result(fill_size=5.0)

    harness._publish_close_result(pos, result, runtime)

    _, payload = harness._event_bus.events[-1]
    assert payload["next_tier_at_pct"] == "trailing"


def test_next_tier_at_pct_is_none_when_all_tiers_done() -> None:
    harness = _Harness()
    harness._parsed_tiers = [
        FixedTierConfig(at_pct=15.0, close_pct=100.0),
        TrailingTierConfig(pullback_pct=10.0, floor_pct=40.0),
    ]
    # tier_index=1 means trailing is current (last tier)
    runtime = TokenRuntime(token_id="tok", original_qty=10.0, tier_index=1)
    pos = _pos()
    result = _result(fill_size=7.0)

    harness._publish_close_result(pos, result, runtime)

    _, payload = harness._event_bus.events[-1]
    assert payload["next_tier_at_pct"] is None
