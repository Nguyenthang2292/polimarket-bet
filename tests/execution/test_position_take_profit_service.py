from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Any, cast

from pytest import MonkeyPatch

from src.execution.market_close_executor import PositionCloseResult
from src.execution.position_take_profit_service import PositionTakeProfitService
from src.execution.wallet_position_provider import WalletPosition
from src.gui.event_bus import AppEventBus


@dataclass
class StubProvider:
    positions: list[WalletPosition]
    last_sync_error: str | None = None

    def sync_positions(self) -> list[WalletPosition]:
        return list(self.positions)


class StubExecutor:
    def __init__(self, result: PositionCloseResult) -> None:
        self.result = result
        self.calls = 0
        self.kwargs: list[dict[str, object]] = []

    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, _position: WalletPosition, **_kwargs: object) -> PositionCloseResult:
        self.calls += 1
        self.kwargs.append(dict(_kwargs))
        return self.result


class RaisingExecutor(StubExecutor):
    async def close_position(self, _position: WalletPosition, **_kwargs: object) -> PositionCloseResult:
        self.calls += 1
        self.kwargs.append(dict(_kwargs))
        raise RuntimeError("close failed")


@dataclass
class FailingSyncProvider:
    positions: list[WalletPosition]
    last_sync_error: str | None = "sync failed"

    def sync_positions(self) -> list[WalletPosition]:
        return list(self.positions)


def _position(
    *,
    token_id: str = "token-1",
    market_id: str = "m-1",
    condition_id: str = "c-1",
    outcome: str = "YES",
    question: str = "Question 1",
    mark_price: float = 0.7,
    best_bid: float | None = None,
    stale: bool = False,
    cost_usdc: float = 5.0,
    net_qty: float = 10.0,
) -> WalletPosition:
    resolved_best_bid = mark_price if best_bid is None else best_bid
    return WalletPosition(
        token_id=token_id,
        market_id=market_id,
        condition_id=condition_id,
        outcome=outcome,
        question=question,
        net_qty=net_qty,
        total_buy_qty=10.0,
        avg_entry_price=0.5,
        cost_usdc=cost_usdc,
        mark_price=mark_price,
        best_bid=resolved_best_bid,
        best_ask=mark_price + 0.01,
        quote_age_seconds=12.0 if stale else 1.0,
        quote_is_stale=stale,
    )


def _assert_close(actual: object, expected: float, *, tol: float = 1e-9) -> None:
    assert isinstance(actual, (int, float))
    assert math.isclose(float(actual), expected, rel_tol=tol, abs_tol=tol)


def test_scan_triggers_close_and_emits_events(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITION_TRIGGERED", lambda payload: seen_events.__setitem__("triggered", payload))
    bus.subscribe("TP_POSITION_CLOSE_RESULT", lambda payload: seen_events.__setitem__("close", payload))
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(mark_price=0.7, stale=False)])
    executor = StubExecutor(
        PositionCloseResult(token_id="token-1", success=True, retry_count=1, order_id="ord-1", status="MATCHED")
    )
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 1
    assert "triggered" in seen_events
    assert "close" in seen_events
    assert "positions" in seen_events
    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows and rows[0]["last_action"] == "CLOSED"


def test_scan_allows_stale_quote_close_when_triggered(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(mark_price=0.7, stale=True)])
    executor = StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 1
    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows and rows[0]["is_stale"] is True
    assert rows[0]["last_action"] == "CLOSED"


def test_scan_triggers_when_pnl_equals_target(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(mark_price=0.6, best_bid=0.6, cost_usdc=5.0, net_qty=10.0)])
    executor = StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 1
    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows and rows[0]["last_action"] == "CLOSED"


def test_scan_with_default_tiers_closes_first_partial_tier(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITION_CLOSE_RESULT", lambda payload: seen_events.__setitem__("close", payload))

    provider = StubProvider(positions=[_position(mark_price=0.6, best_bid=0.6, cost_usdc=5.0, net_qty=10.0)])
    executor = StubExecutor(
        PositionCloseResult(
            token_id="token-1",
            success=True,
            retry_count=1,
            status="MATCHED",
            fill_price=0.6,
            fill_size=3.0,
        )
    )
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 1
    _assert_close(executor.kwargs[0]["override_qty"], 3.0)
    assert cast(Any, service)._tiers_have_override() is True
    close_payload = cast(dict[str, Any], seen_events["close"])
    assert close_payload["total_tiers"] == 3
    _assert_close(close_payload["partial_close_pct"], 30.0)
    assert close_payload["next_tier_at_pct"] == 30.0


def test_partial_tp_first_scan_closes_configured_tier_qty_and_advances(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITION_CLOSE_RESULT", lambda payload: seen_events.__setitem__("close", payload))
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(mark_price=0.6, best_bid=0.6, cost_usdc=5.0, net_qty=10.0)])
    executor = StubExecutor(
        PositionCloseResult(
            token_id="token-1",
            success=True,
            retry_count=1,
            order_id="ord-partial",
            status="MATCHED",
            fill_price=0.6,
            fill_size=3.0,
        )
    )
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=50.0,
        scan_interval_sec=1,
    )
    service.apply_config(
        {
            "tp_tiers": [
                {"at_pct": 15, "close_pct": 30},
                {"at_pct": 30, "close_pct": 50},
                {"trailing": {"pullback_pct": 10, "floor_pct": 40}},
            ]
        }
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 1
    _assert_close(executor.kwargs[0]["override_qty"], 3.0)

    runtime = cast(Any, service)._token_runtime["token-1"]
    _assert_close(runtime.original_qty, 10.0)
    assert runtime.tier_index == 1
    assert runtime.tiers_done == 1
    assert runtime.state == "IDLE"

    close_payload = cast(dict[str, Any], seen_events["close"])
    assert close_payload["tier_index"] == 0
    assert close_payload["total_tiers"] == 3
    _assert_close(close_payload["partial_close_pct"], 30.0)
    _assert_close(close_payload["remaining_qty"], 7.0)
    _assert_close(close_payload["cost_usdc"], 1.5)
    assert close_payload["next_tier_at_pct"] == 30.0

    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows
    _assert_close(rows[0]["partial_close_qty"], 3.0)
    assert rows[0]["tier_index"] == 1


def test_scan_does_not_trigger_when_pnl_below_target(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(mark_price=0.54, best_bid=0.54, cost_usdc=5.0, net_qty=10.0)])
    executor = StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 0
    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows and rows[0]["will_trigger"] == "NO"


def test_scan_skips_when_cost_zero(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(mark_price=0.7, best_bid=0.7, cost_usdc=0.0)])
    executor = StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 0
    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows and rows[0]["last_error"] == "COST_ZERO"


def test_tp_cancelling_clears_after_failed_close(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    provider = StubProvider(positions=[_position(mark_price=0.7, best_bid=0.7)])
    executor = RaisingExecutor(PositionCloseResult(token_id="token-1", success=False, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    assert service.tp_cancelling_event.is_set() is False


def test_start_stop_loop_without_deadlock(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1)),  # type: ignore[arg-type]
        event_bus=bus,
        enabled=False,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    for _ in range(3):
        service.start()
        time.sleep(0.02)
        service.stop()

    assert service.is_scan_enabled() is False


def test_manual_wallet_position_is_detected_and_closed(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITION_TRIGGERED", lambda payload: seen_events.__setitem__("triggered", payload))
    bus.subscribe("TP_POSITION_CLOSE_RESULT", lambda payload: seen_events.__setitem__("close", payload))

    provider = StubProvider(
        positions=[
            _position(
                token_id="manual-token-1",
                market_id="manual-market",
                condition_id="manual-condition",
                outcome="NO",
                question="Manual Wallet Position",
                mark_price=0.9,
                best_bid=0.9,
                cost_usdc=5.0,
                net_qty=10.0,
            )
        ]
    )
    executor = StubExecutor(
        PositionCloseResult(token_id="manual-token-1", success=True, retry_count=1, status="MATCHED")
    )
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 1
    triggered = cast(dict[str, Any], seen_events["triggered"])
    assert triggered["token_id"] == "manual-token-1"
    close_result = cast(dict[str, Any], seen_events["close"])
    assert close_result["token_id"] == "manual-token-1"
    assert close_result["success"] is True


def test_effective_threshold_falls_back_to_global_when_no_override(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=11.0,
        scan_interval_sec=1,
    )

    row = cast(Any, service)._build_row(_position(token_id="token-1", mark_price=0.55, best_bid=0.55))
    _assert_close(row["threshold_pct"], 11.0)
    _assert_close(row["base_threshold_pct"], 11.0)
    assert row["override_threshold_pct"] is None
    assert row["threshold_source"] == "global"
    assert row["has_override"] is False


def test_effective_threshold_uses_override_and_trigger_logic(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(token_id="token-1", mark_price=0.6, best_bid=0.6, cost_usdc=5.0, net_qty=10.0)])
    executor = StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=20.0,
        scan_interval_sec=1,
    )

    service.set_target_pct_override("token-1", 10.0)
    cast(Any, service)._run_scan_cycle()
    bus.drain()

    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows
    _assert_close(rows[0]["threshold_pct"], 10.0)
    _assert_close(rows[0]["base_threshold_pct"], 20.0)
    _assert_close(rows[0]["override_threshold_pct"], 10.0)
    assert rows[0]["threshold_source"] == "override"
    assert rows[0]["has_override"] is True
    assert rows[0]["last_action"] == "CLOSED"


def test_clear_override_reverts_row_to_global_threshold(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=15.0,
        scan_interval_sec=1,
    )

    service.set_target_pct_override("token-1", 9.0)
    _assert_close(service.get_target_pct_override("token-1"), 9.0)
    assert service.clear_target_pct_override("token-1") is True
    assert service.get_target_pct_override("token-1") is None
    assert service.clear_target_pct_override("token-1") is False

    row = cast(Any, service)._build_row(_position(token_id="token-1", mark_price=0.55, best_bid=0.55))
    _assert_close(row["threshold_pct"], 15.0)
    assert row["threshold_source"] == "global"


def test_prune_removes_override_and_position_state_for_inactive_tokens(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = StubProvider(positions=[_position(token_id="token-1")])
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    service.set_target_pct_override("stale-token", 8.0)
    cast(Any, service)._position_state["stale-token"] = {"last_action": "TRIGGERED", "last_error": ""}

    cast(Any, service)._run_scan_cycle()

    assert service.get_target_pct_override("stale-token") is None
    assert "stale-token" not in cast(Any, service)._position_state


def test_set_and_clear_override_wake_scan_event(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    wake_event = cast(Any, service)._wake_event
    wake_event.clear()
    service.set_target_pct_override("token-1", 9.5)
    assert wake_event.is_set() is True

    wake_event.clear()
    service.clear_target_pct_override("token-1")
    assert wake_event.is_set() is True


# ---------------------------------------------------------------------------
# trigger_close — thread-safety and correctness tests
# ---------------------------------------------------------------------------


def test_trigger_close_returns_false_for_empty_token_id(monkeypatch: MonkeyPatch) -> None:
    """trigger_close must reject blank/empty token IDs immediately."""
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="t", success=True, retry_count=0)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    assert service.trigger_close("") is False
    assert service.trigger_close("   ") is False
    assert cast(Any, service)._manual_trigger_queue.empty()


def test_trigger_close_returns_false_when_position_unknown(monkeypatch: MonkeyPatch) -> None:
    """trigger_close returns False when the token has no cached position."""
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="t", success=True, retry_count=0)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    assert service.trigger_close("no-such-token") is False
    assert cast(Any, service)._manual_trigger_queue.empty()


def test_trigger_close_posts_to_queue_not_pending(monkeypatch: MonkeyPatch) -> None:
    """trigger_close must NOT touch _pending_queue directly (thread-safety).

    After the call, the token must be in _manual_trigger_queue only.
    _pending_queue is only populated later by _drain_manual_triggers on the worker thread.
    """
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    pos = _position(token_id="token-1", mark_price=0.3)
    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[pos]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=0)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )
    # Seed _latest_positions_by_token without running a full scan cycle
    cast(Any, service)._latest_positions_by_token["token-1"] = pos

    result = service.trigger_close("token-1")

    assert result is True
    assert cast(Any, service)._manual_trigger_queue.get_nowait() == "token-1"
    # _pending_queue must NOT have been touched by trigger_close itself
    assert len(cast(Any, service)._pending_queue) == 0


def test_trigger_close_wakes_event(monkeypatch: MonkeyPatch) -> None:
    """trigger_close must set _wake_event so the service loop wakes promptly."""
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    pos = _position(token_id="token-1", mark_price=0.3)
    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[pos]),  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=0)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )
    cast(Any, service)._latest_positions_by_token["token-1"] = pos
    cast(Any, service)._wake_event.clear()

    service.trigger_close("token-1")

    assert cast(Any, service)._wake_event.is_set()


def test_trigger_close_executes_close_on_next_scan_cycle(monkeypatch: MonkeyPatch) -> None:
    """After trigger_close, the next _run_scan_cycle drains the queue and closes via FOK→IOC→chunk."""
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    close_events: list[object] = []
    bus.subscribe("TP_POSITION_CLOSE_RESULT", close_events.append)

    # Position PnL is well below target (0.3 mark on 0.5 entry = loss) so normal scan won't trigger.
    pos = _position(token_id="token-1", mark_price=0.3, best_bid=0.3)
    executor = StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[pos]),  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=50.0,  # high threshold — normal scan won't trigger
        scan_interval_sec=1,
    )

    # First cycle populates _latest_positions_by_token without triggering close.
    cast(Any, service)._run_scan_cycle()
    bus.drain()
    assert executor.calls == 0

    # Manual close request from "GUI thread".
    assert service.trigger_close("token-1") is True

    # Second cycle picks up the manual trigger via _drain_manual_triggers.
    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 1
    assert len(close_events) == 1
    result_payload = cast(dict[str, Any], close_events[0])
    assert result_payload.get("success") is True


def test_trigger_close_idempotent_when_already_in_flight(monkeypatch: MonkeyPatch) -> None:
    """If a token is already TRIGGERED/IN_FLIGHT, _enqueue_trigger's guard prevents double close."""
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    pos = _position(token_id="token-1", mark_price=0.3, best_bid=0.3)
    executor = StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[pos]),  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=50.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()  # populate _latest_positions_by_token

    # Simulate token already in TRIGGERED state from a prior close attempt.
    from src.execution.position_take_profit.models import TokenRuntime as _TR
    runtime = _TR(token_id="token-1")
    runtime.state = "TRIGGERED"
    cast(Any, service)._token_runtime["token-1"] = runtime

    # Two manual close calls back-to-back — should still only enqueue once.
    service.trigger_close("token-1")
    service.trigger_close("token-1")
    cast(Any, service)._run_scan_cycle()

    # _enqueue_trigger guard blocks the second trigger; executor called at most once.
    assert executor.calls <= 1


def test_sync_failure_guard_skips_prune(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = FailingSyncProvider(positions=[])
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1)),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    service.set_target_pct_override("token-keep", 7.5)
    cast(Any, service)._position_state["token-keep"] = {"last_action": "TRIGGERED", "last_error": ""}

    cast(Any, service)._run_scan_cycle()

    _assert_close(service.get_target_pct_override("token-keep"), 7.5)
    assert "token-keep" in cast(Any, service)._position_state


def test_non_retryable_orderbook_missing_error_stops_future_retries(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = StubProvider(positions=[_position(token_id="token-missing-book", mark_price=0.7, best_bid=0.7)])
    executor = StubExecutor(
        PositionCloseResult(
            token_id="token-missing-book",
            success=False,
            retry_count=1,
            error=(
                "CLOB order failed: PolyApiException[status_code=400, error_message={'error': "
                "'the orderbook 123456 does not exist'}]"
            ),
        )
    )
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    cast(Any, service)._run_scan_cycle()

    assert executor.calls == 1
    runtime = cast(Any, service)._token_runtime["token-missing-book"]
    assert runtime.state == "DONE"
    assert cast(Any, service)._position_state["token-missing-book"]["last_error"] == "NON_RETRYABLE_CLOSE_ERROR"


def test_non_retryable_maker_address_not_allowed_error_stops_future_retries(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = StubProvider(positions=[_position(token_id="token-maker-not-allowed", mark_price=0.7, best_bid=0.7)])
    executor = StubExecutor(
        PositionCloseResult(
            token_id="token-maker-not-allowed",
            success=False,
            retry_count=1,
            error=(
                "CLOB order failed: PolyApiException[status_code=400, error_message={'error': "
                "'maker address not allowed, please use the deposit wallet flow'}]"
            ),
        )
    )
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    cast(Any, service)._run_scan_cycle()

    assert executor.calls == 1
    runtime = cast(Any, service)._token_runtime["token-maker-not-allowed"]
    assert runtime.state == "DONE"
    assert cast(Any, service)._position_state["token-maker-not-allowed"]["last_error"] == "NON_RETRYABLE_CLOSE_ERROR"


def test_scheduler_skips_pending_close_when_reference_quote_unavailable(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    invalid_quote_position = WalletPosition(
        token_id="token-quote-missing",
        market_id="m-quote",
        condition_id="c-quote",
        outcome="YES",
        question="Quote Missing",
        net_qty=10.0,
        total_buy_qty=10.0,
        avg_entry_price=0.5,
        cost_usdc=5.0,
        mark_price=0.0,
        best_bid=None,
        best_ask=None,
        quote_age_seconds=1.0,
        quote_is_stale=False,
    )
    provider = StubProvider(positions=[invalid_quote_position])
    executor = StubExecutor(PositionCloseResult(token_id="token-quote-missing", success=True, retry_count=1))
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    from src.execution.position_take_profit.models import TokenRuntime as _TR

    runtime = _TR(
        token_id="token-quote-missing",
        state="RETRY_PENDING",
        cycle_id=1,
        idempotency_key="token-quote-missing:1",
        retry_count=1,
    )
    cast(Any, service)._token_runtime["token-quote-missing"] = runtime
    cast(Any, service)._pending_queue.append("token-quote-missing")
    cast(Any, service)._pending_set.add("token-quote-missing")

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert executor.calls == 0
    runtime_after = cast(Any, service)._token_runtime["token-quote-missing"]
    assert runtime_after.state == "DONE"
    assert cast(Any, service)._position_state["token-quote-missing"]["last_error"] == "QUOTE_UNAVAILABLE"
    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows and rows[0]["last_action"] == "SKIPPED"
    assert rows[0]["last_error"] == "QUOTE_UNAVAILABLE"


def test_trigger_event_includes_threshold_source_and_base(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITION_TRIGGERED", lambda payload: seen_events.__setitem__("triggered", payload))

    provider = StubProvider(positions=[_position(token_id="token-1", mark_price=0.6, best_bid=0.6, cost_usdc=5.0, net_qty=10.0)])
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=StubExecutor(PositionCloseResult(token_id="token-1", success=True, retry_count=1)),  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=20.0,
        scan_interval_sec=1,
    )

    service.set_target_pct_override("token-1", 10.0)
    cast(Any, service)._run_scan_cycle()
    bus.drain()

    payload = cast(dict[str, Any], seen_events["triggered"])
    _assert_close(payload["threshold_pct"], 10.0)
    assert payload["threshold_source"] == "override"
    _assert_close(payload["base_threshold_pct"], 20.0)
