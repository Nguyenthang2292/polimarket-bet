# pyright: reportPrivateUsage=false

"""Tests for BTCAutoTPMixin._btca_tp_settle_active_position.

Locks the fix for: TP-closed positions leaving 'active position pending settlement'
log spam due to session_manager.active_position never being cleared.

Root cause: btc_auto_runtime_mixin._tick() only clears active_position when the
market expires. When TP closes a position early, _btca_tp_on_position_close_result
must now call _btca_tp_settle_active_position to do it instead.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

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
            def _on_trade_result(won: bool, signal_direction: str) -> None:
                _ = signal_direction
                self.signal_won.append(bool(won))

            self._signal_engine = SimpleNamespace(
                on_trade_result=_on_trade_result,
            )

    # -- BTCAutoTPMixin protocol stubs --

    def _payload_dict(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        return dict(cast(dict[str, Any], payload))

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


def test_settle_accepts_outcome_alias_up_for_yes() -> None:
    """Outcome aliases should not block settlement for equivalent directions."""
    sm = _StubSessionManager(active_position=_active_position(outcome="YES"))
    harness = _Harness(session_manager=sm)
    harness._btca_tp_settle_active_position(_close_event(outcome="UP"))
    assert sm.cleared


def test_settle_matches_by_order_id_when_market_id_missing() -> None:
    """Some payloads may omit market_id; matching by order_id should still settle."""
    sm = _StubSessionManager(active_position=_active_position(market_id="market-1"))
    harness = _Harness(session_manager=sm)
    event = _close_event(market_id="")
    event["order_id"] = "ord-1"
    harness._btca_tp_settle_active_position(event)
    assert sm.cleared


def test_normalize_row_includes_countdown_from_payload_closes_at() -> None:
    """When payload includes closes_at, row should render countdown."""
    harness = _Harness(session_manager=_StubSessionManager(active_position=None))
    closes_at = datetime.now(timezone.utc) + timedelta(seconds=95)

    row = harness._btca_tp_normalize_position_row(
        {
            "token_id": "tok-1",
            "market_id": "market-1",
            "market": "BTC 15m",
            "outcome": "YES",
            "qty": 1.0,
            "avg_entry": 0.45,
            "cost_usdc": 10.0,
            "current_usdc": 10.5,
            "quote_age_sec": 0.4,
            "closes_at": closes_at.isoformat(),
        }
    )

    assert row is not None
    assert row["countdown"] != "-"
    countdown_seconds = float(row["_countdown_seconds"])
    assert 0.0 < countdown_seconds <= 95.0


def test_normalize_row_uses_active_position_closes_at_when_row_missing_deadline() -> None:
    """Fallback to active_position closes_at for current running order row."""
    active = _active_position(market_id="market-1", outcome="YES")
    active["closes_at"] = (datetime.now(timezone.utc) + timedelta(seconds=75)).isoformat()
    sm = _StubSessionManager(active_position=active)
    harness = _Harness(session_manager=sm)

    row = harness._btca_tp_normalize_position_row(
        {
            "token_id": "tok-1",
            "market_id": "market-1",
            "market": "BTC 15m",
            "outcome": "YES",
            "qty": 1.0,
            "avg_entry": 0.45,
            "cost_usdc": 10.0,
            "current_usdc": 10.5,
            "quote_age_sec": 0.4,
        }
    )

    assert row is not None
    assert row["countdown"] != "-"
    countdown_seconds = float(row["_countdown_seconds"])
    assert 0.0 < countdown_seconds <= 75.0


def test_normalize_row_parses_countdown_from_market_series_when_deadline_missing() -> None:
    """When closes_at is missing, parse ET series time window from market label."""
    harness = _Harness(session_manager=_StubSessionManager(active_position=None))
    et_now = datetime.now(ZoneInfo("America/New_York"))
    end_et = et_now + timedelta(minutes=6)
    start_et = end_et - timedelta(minutes=5)
    start_clock = start_et.strftime("%I:%M%p").lstrip("0")
    end_clock = end_et.strftime("%I:%M%p").lstrip("0")
    market = f"BNB Up or Down - {end_et.strftime('%B')} {end_et.day}, {start_clock}-{end_clock} ET"

    row = harness._btca_tp_normalize_position_row(
        {
            "token_id": "tok-1",
            "market_id": "market-1",
            "market": market,
            "outcome": "UP",
            "qty": 1.0,
            "avg_entry": 0.68,
            "cost_usdc": 1.46,
            "current_usdc": 1.77,
            "quote_age_sec": 0.0,
        }
    )

    assert row is not None
    assert row["countdown"] != "-"
    countdown_seconds = float(row["_countdown_seconds"])
    assert countdown_seconds > 0.0


def test_outcome_color_maps_up_down_to_green_red() -> None:
    assert _Harness._btca_tp_outcome_color("UP") == (123, 237, 159)
    assert _Harness._btca_tp_outcome_color("YES") == (123, 237, 159)
    assert _Harness._btca_tp_outcome_color("DOWN") == (255, 107, 107)
    assert _Harness._btca_tp_outcome_color("NO") == (255, 107, 107)


def test_current_value_color_uses_cost_comparison() -> None:
    assert _Harness._btca_tp_value_delta_color(2.11, 1.98) == (123, 237, 159)
    assert _Harness._btca_tp_value_delta_color(1.90, 1.98) == (255, 107, 107)
    assert _Harness._btca_tp_value_delta_color(1.98, 1.98) == (220, 220, 220)


def test_last_action_color_maps_key_states() -> None:
    assert _Harness._btca_tp_last_action_color("CLOSED") == (123, 237, 159)
    assert _Harness._btca_tp_last_action_color("FAILED") == (255, 107, 107)
    assert _Harness._btca_tp_last_action_color("TRIGGERED") == (255, 214, 10)
    assert _Harness._btca_tp_last_action_color("NONE") == (160, 160, 160)


def test_market_display_lines_split_series_into_second_line() -> None:
    line_1, line_2 = _Harness._btca_tp_market_display_lines("Bitcoin Up or Down - April 14, 2:15AM-2:20AM ET")
    assert line_1 == "Bitcoin Up or Down"
    assert line_2 == "April 14, 2:15AM-2:20AM ET"


def test_market_display_lines_without_series_has_empty_second_line() -> None:
    line_1, line_2 = _Harness._btca_tp_market_display_lines("Bitcoin Up or Down")
    assert line_1 == "Bitcoin Up or Down"
    assert line_2 == ""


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
