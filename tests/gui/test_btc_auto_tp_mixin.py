"""Tests for BTCAutoTPMixin._btca_tp_settle_active_position.

Locks the fix for: TP-closed positions leaving 'active position pending settlement'
log spam due to session_manager.active_position never being cleared.

Root cause: btc_auto_runtime_mixin._tick() only clears active_position when the
market expires. When TP closes a position early, _btca_tp_on_position_close_result
must now call _btca_tp_settle_active_position to do it instead.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from src.gui.panels.btc_auto_parts.btc_auto_tp_mixin import BTCAutoTPMixin


# ---------------------------------------------------------------------------
# Harness helpers
# ---------------------------------------------------------------------------


class _StubState:
    def __init__(self, active_position: dict[str, Any] | None = None) -> None:
        self.active_position = active_position


class _StubSessionManager:
    def __init__(self, active_position: dict[str, Any] | None = None) -> None:
        self._state = _StubState(active_position)
        self.trade_results: list[float] = []
        self.cleared = False
        self.stop_reason: str | None = None

    def get_state(self) -> _StubState:
        return self._state

    def on_trade_result(self, pnl_usdc: float) -> str | None:
        self.trade_results.append(pnl_usdc)
        return self.stop_reason

    def clear_active_position(self) -> None:
        self._state.active_position = None
        self.cleared = True


class _Harness(BTCAutoTPMixin):
    """Minimal harness that wires BTCAutoTPMixin to stub collaborators."""

    def __init__(
        self,
        *,
        session_manager: _StubSessionManager | None = None,
        with_signal_engine: bool = False,
        with_emit_runtime: bool = True,
    ) -> None:
        self._session_manager = session_manager
        self._tp_subscriptions_bound = False
        self._tp_proxy = None
        self._tp_service = None
        self._tp_engine_state = "STOPPED"
        self._tp_positions: list[dict[str, Any]] = []
        self._tp_logs: list[tuple[str, Any]] = []
        self._tp_expanded_rows: set[str] = set()
        self._tp_locked = False
        self.emitted: list[dict[str, Any]] = []
        self.signal_won: list[bool] = []

        if with_emit_runtime:
            self._emit_runtime = lambda payload: self.emitted.append(dict(payload))  # type: ignore[method-assign]

        if with_signal_engine:
            self._signal_engine = SimpleNamespace(
                on_trade_result=lambda won, signal_direction: self.signal_won.append(bool(won))
            )

    # -- BTCAutoTPMixin protocol stubs --

    def _payload_dict(self, payload: Any) -> dict[str, Any]:
        return dict(payload) if isinstance(payload, dict) else {}

    def _set_text_value(self, _tag: str, _value: str) -> None:
        pass

    def _set_text_color(self, _tag: str, _color: Any) -> None:
        pass

    def _status_color(self, _state: str) -> tuple[int, int, int]:
        return (255, 255, 255)

    def _format_timestamp(self, _value: Any) -> str:
        return ""

    def _truncate(self, text: str, max_len: int) -> str:
        return text[:max_len]

    def _btca_tp_append_log(self, message: str, *, level: str = "info", timestamp: Any = None) -> None:
        self._tp_logs.append((message, level))


def _active_position(
    *,
    market_id: str = "market-1",
    outcome: str = "YES",
    amount_usdc: float = 10.0,
    entry_price: float = 0.5,
) -> dict[str, Any]:
    return {
        "market_id": market_id,
        "outcome": outcome,
        "amount_usdc": amount_usdc,
        "entry_price": entry_price,
        "closes_at": "2099-01-01T00:00:00+00:00",
        "order_id": "ord-1",
        "status": "OPEN",
    }


def _close_event(
    *,
    market_id: str = "market-1",
    outcome: str = "YES",
    fill_price: float | None = 0.7,
    fill_size: float | None = 20.0,
    success: bool = True,
) -> dict[str, Any]:
    return {
        "market_id": market_id,
        "market": "Some question text",
        "outcome": outcome,
        "success": success,
        "fill_price": fill_price,
        "fill_size": fill_size,
        "action": "CLOSE",
        "error": "",
        "token_id": "tok-1",
    }


# ---------------------------------------------------------------------------
# Tests: no-op guard conditions
# ---------------------------------------------------------------------------


def test_settle_noop_when_no_session_manager() -> None:
    """No session_manager means nothing to clear — method must not raise."""
    harness = _Harness(session_manager=None)
    harness._btca_tp_settle_active_position(_close_event())
    # No exception; no emitted events.
    assert harness.emitted == []


def test_settle_noop_when_active_position_is_none() -> None:
    """If there is no active position, event is irrelevant."""
    sm = _StubSessionManager(active_position=None)
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event())
    assert not sm.cleared
    assert sm.trade_results == []


def test_settle_noop_when_market_id_missing_in_event() -> None:
    """Event with blank market_id cannot be matched — skip."""
    sm = _StubSessionManager(active_position=_active_position())
    harness = _Harness(session_manager=sm)
    event = _close_event()
    event["market_id"] = ""
    harness._btca_tp_settle_active_position(event)
    assert not sm.cleared


def test_settle_noop_when_market_id_mismatch() -> None:
    """Different market_id → not our position → no-op."""
    sm = _StubSessionManager(active_position=_active_position(market_id="market-1"))
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event(market_id="market-OTHER"))
    assert not sm.cleared
    assert sm.trade_results == []


def test_settle_noop_when_outcome_mismatch() -> None:
    """Same market but wrong outcome (YES vs NO) → not our position → no-op."""
    sm = _StubSessionManager(active_position=_active_position(outcome="YES"))
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event(outcome="NO"))
    assert not sm.cleared


# ---------------------------------------------------------------------------
# Tests: correct settlement behavior
# ---------------------------------------------------------------------------


def test_settle_clears_active_position_on_match() -> None:
    """Core behavior: matching event clears active_position in session_manager."""
    sm = _StubSessionManager(active_position=_active_position())
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event())
    assert sm.cleared
    assert sm._state.active_position is None


def test_settle_computes_pnl_correctly() -> None:
    """PnL = fill_price * fill_size - amount_usdc."""
    # fill_price=0.7, fill_size=20, amount_usdc=10 → proceeds=14, pnl=4
    sm = _StubSessionManager(active_position=_active_position(amount_usdc=10.0))
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event(fill_price=0.7, fill_size=20.0))
    assert len(sm.trade_results) == 1
    assert abs(sm.trade_results[0] - 4.0) < 1e-9


def test_settle_pnl_fallback_zero_when_fill_price_none() -> None:
    """If fill_price is missing, fall back to 0.0 PnL (can't compute precisely)."""
    sm = _StubSessionManager(active_position=_active_position(amount_usdc=10.0))
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event(fill_price=None, fill_size=20.0))
    assert sm.cleared
    assert sm.trade_results == [0.0]


def test_settle_pnl_fallback_zero_when_fill_size_none() -> None:
    """If fill_size is missing, fall back to 0.0 PnL."""
    sm = _StubSessionManager(active_position=_active_position(amount_usdc=10.0))
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event(fill_price=0.7, fill_size=None))
    assert sm.cleared
    assert sm.trade_results == [0.0]


def test_settle_emits_trade_result_runtime_event() -> None:
    """TRADE_RESULT must be emitted so the BTCA runtime UI updates."""
    sm = _StubSessionManager(active_position=_active_position(amount_usdc=10.0))
    harness = _Harness(session_manager=sm, with_emit_runtime=True)
    harness._btca_tp_settle_active_position(_close_event(fill_price=0.7, fill_size=20.0))
    trade_events = [e for e in harness.emitted if e.get("type") == "TRADE_RESULT"]
    assert len(trade_events) == 1
    assert abs(trade_events[0]["pnl_usdc"] - 4.0) < 1e-9
    assert trade_events[0].get("source") == "tp_early_close"


def test_settle_emits_stopped_event_when_session_stop_triggered() -> None:
    """If on_trade_result triggers a stop (TP/SL hit), STOPPED event must be emitted."""
    sm = _StubSessionManager(active_position=_active_position())
    sm.stop_reason = "TAKE_PROFIT"
    harness = _Harness(session_manager=sm, with_emit_runtime=True)
    harness._btca_tp_settle_active_position(_close_event())
    stopped_events = [e for e in harness.emitted if e.get("type") == "STOPPED"]
    assert len(stopped_events) == 1
    assert stopped_events[0]["reason"] == "TAKE_PROFIT"


def test_settle_notifies_signal_engine() -> None:
    """signal_engine.on_trade_result must be called so ML model stays updated."""
    sm = _StubSessionManager(active_position=_active_position(amount_usdc=10.0))
    harness = _Harness(session_manager=sm, with_signal_engine=True)
    harness._btca_tp_settle_active_position(_close_event(fill_price=0.7, fill_size=20.0))
    # pnl=4.0 ≥ 0 → won=True
    assert harness.signal_won == [True]


def test_settle_signal_engine_won_false_on_negative_pnl() -> None:
    """Negative PnL → signal_engine told it was a loss."""
    sm = _StubSessionManager(active_position=_active_position(amount_usdc=10.0))
    harness = _Harness(session_manager=sm, with_signal_engine=True)
    # fill_price=0.3, fill_size=20 → proceeds=6 < cost=10 → pnl=-4
    harness._btca_tp_settle_active_position(_close_event(fill_price=0.3, fill_size=20.0))
    assert harness.signal_won == [False]


# ---------------------------------------------------------------------------
# Integration: _btca_tp_on_position_close_result triggers settlement
# ---------------------------------------------------------------------------


def test_on_close_result_success_settles_active_position() -> None:
    """Full path: success=True + matching market → active_position cleared."""
    sm = _StubSessionManager(active_position=_active_position(amount_usdc=5.0))
    harness = _Harness(session_manager=sm, with_emit_runtime=True)
    harness._btca_tp_on_position_close_result(_close_event(fill_price=0.6, fill_size=10.0))
    assert sm.cleared
    # pnl = 0.6 * 10 - 5 = 1.0
    assert abs(sm.trade_results[0] - 1.0) < 1e-9


def test_on_close_result_failure_does_not_settle() -> None:
    """success=False → position is still open, do NOT clear active_position."""
    sm = _StubSessionManager(active_position=_active_position())
    harness = _Harness(session_manager=sm)
    harness._btca_tp_on_position_close_result(_close_event(success=False))
    assert not sm.cleared
    assert sm.trade_results == []


def test_on_close_result_success_different_market_does_not_settle() -> None:
    """success=True but different market → not our position, active_position untouched."""
    sm = _StubSessionManager(active_position=_active_position(market_id="market-1"))
    harness = _Harness(session_manager=sm)
    harness._btca_tp_on_position_close_result(_close_event(success=True, market_id="market-99"))
    assert not sm.cleared
