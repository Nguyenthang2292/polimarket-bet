from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.execution.position_take_profit.models import (
    DEFAULT_TP_TIERS,
    FixedTierConfig,
    TokenRuntime,
    TrailingTierConfig,
)
from src.execution.position_take_profit.rows_mixin import PositionTakeProfitRowsMixin
from src.execution.wallet_position_provider import WalletPosition


def _pos(
    *,
    token_id: str = "tok",
    net_qty: float = 10.0,
    cost_usdc: float = 10.0,
    best_bid: float = 0.65,
    mark_price: float = 0.65,
    avg_entry_price: float = 1.0,
) -> WalletPosition:
    return WalletPosition(
        token_id=token_id,
        market_id="mkt",
        condition_id="cond",
        outcome="YES",
        question="Q?",
        net_qty=net_qty,
        total_buy_qty=net_qty,
        avg_entry_price=avg_entry_price,
        cost_usdc=cost_usdc,
        mark_price=mark_price,
        best_bid=best_bid,
        best_ask=None,
        quote_age_seconds=1.0,
        quote_is_stale=False,
    )


@dataclass
class _Harness(PositionTakeProfitRowsMixin):
    _position_state: dict = field(default_factory=dict)
    _target_pct: float = 15.0
    _target_pct_overrides: dict = field(default_factory=dict)
    _override_lock: threading.RLock = field(default_factory=threading.RLock)
    _token_runtime: dict = field(default_factory=dict)
    _parsed_tiers: list = field(default_factory=lambda: list(DEFAULT_TP_TIERS))
    _tiers_active: bool = True
    _skip_reason_counts: dict = field(default_factory=dict)
    _allow_stale_quote_close: bool = True

    def _tiers_have_override(self) -> bool:
        return self._tiers_active and bool(self._parsed_tiers)

    def _get_close_qty(self, token_id: str, pnl_pct: float, net_qty: float) -> float | None:
        return None

    def _is_row_stale(self, position: WalletPosition) -> bool:
        return bool(position.quote_is_stale)

    def _count_skip_reason(self, reason: str) -> None:
        self._skip_reason_counts[reason] = self._skip_reason_counts.get(reason, 0) + 1

    def _publish_log(self, message: str, *, level: str = "info") -> None:
        pass

    def _max_pending_age_seconds(self, _now: Any) -> float:
        return 0.0

    def _next_tier_at_pct(self, token_id: str) -> Any:
        runtime = self._token_runtime.get(token_id)
        if runtime is None or not self._tiers_have_override():
            return None
        tiers = self._parsed_tiers
        if runtime.tier_index >= len(tiers):
            return None
        tier = tiers[runtime.tier_index]
        if isinstance(tier, FixedTierConfig):
            return tier.at_pct
        if isinstance(tier, TrailingTierConfig):
            return "trailing"
        return None


# ── original_cost_usdc captured once ─────────────────────────────────────────

def test_original_cost_usdc_captured_on_first_build_row() -> None:
    harness = _Harness()
    pos = _pos(cost_usdc=10.0, net_qty=10.0)

    harness._build_row(pos)

    runtime = harness._token_runtime.get("tok")
    assert runtime is not None
    assert runtime.original_cost_usdc == 10.0


def test_original_cost_usdc_not_overwritten_by_subsequent_build_row() -> None:
    harness = _Harness()
    pos_full = _pos(cost_usdc=10.0, net_qty=10.0)
    harness._build_row(pos_full)

    runtime = harness._token_runtime["tok"]
    assert runtime.original_cost_usdc == 10.0

    # Simulate partial close: position shrinks, cost_usdc shrinks too
    pos_partial = _pos(cost_usdc=7.0, net_qty=7.0)
    harness._build_row(pos_partial)

    assert runtime.original_cost_usdc == 10.0, "original cost must not be overwritten"


def test_original_qty_captured_on_first_build_row() -> None:
    harness = _Harness()
    pos = _pos(net_qty=10.0)

    harness._build_row(pos)

    runtime = harness._token_runtime["tok"]
    assert runtime.original_qty == 10.0


def test_original_qty_not_overwritten_after_partial_close() -> None:
    harness = _Harness()
    harness._build_row(_pos(net_qty=10.0))

    runtime = harness._token_runtime["tok"]
    assert runtime.original_qty == 10.0

    harness._build_row(_pos(net_qty=7.0))
    assert runtime.original_qty == 10.0


# ── will_trigger logic ────────────────────────────────────────────────────────

def test_build_row_will_trigger_no_when_pnl_below_threshold() -> None:
    harness = _Harness()
    harness._tiers_active = False  # use simple threshold mode
    # cost=10, price=0.65 → current_usdc=6.5, pnl_pct = -35% < 15%
    row = harness._build_row(_pos(cost_usdc=10.0, best_bid=0.65, net_qty=10.0))

    assert row["will_trigger"] == "NO"


def test_build_row_will_trigger_yes_when_pnl_meets_threshold() -> None:
    harness = _Harness()
    harness._tiers_active = False  # use simple threshold mode
    # cost=10, price=0.9*10=9, pnl_pct=90% ≥ 15%
    row = harness._build_row(_pos(cost_usdc=5.0, best_bid=0.9, net_qty=10.0))

    assert row["will_trigger"] in {"YES", "STALE"}


# ── runtime overlay ───────────────────────────────────────────────────────────

def test_apply_runtime_overlay_updates_tier_index() -> None:
    harness = _Harness()
    runtime = TokenRuntime(token_id="tok", tier_index=2, original_qty=10.0)
    harness._token_runtime["tok"] = runtime

    rows = [{"token_id": "tok", "runtime_state": "IDLE", "retry_count": 0,
             "pending_age_sec": None, "tier_index": 0, "original_qty": 0.0}]
    harness._apply_runtime_overlay(rows)

    assert rows[0]["tier_index"] == 2
    assert rows[0]["original_qty"] == 10.0
