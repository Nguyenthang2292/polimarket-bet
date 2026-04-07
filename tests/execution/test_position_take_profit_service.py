from __future__ import annotations

from dataclasses import dataclass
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

    def sync_positions(self) -> list[WalletPosition]:
        return list(self.positions)


class StubExecutor:
    def __init__(self, result: PositionCloseResult) -> None:
        self.result = result
        self.calls = 0

    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, _position: WalletPosition) -> PositionCloseResult:
        self.calls += 1
        return self.result


class RaisingExecutor(StubExecutor):
    async def close_position(self, _position: WalletPosition) -> PositionCloseResult:
        self.calls += 1
        raise RuntimeError("close failed")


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


def test_scan_marks_stale_and_skips_close(monkeypatch: MonkeyPatch) -> None:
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

    assert executor.calls == 0
    positions_payload = cast(dict[str, Any], seen_events["positions"])
    rows = cast(list[dict[str, Any]], positions_payload.get("positions", []))
    assert rows and rows[0]["will_trigger"] == "STALE"
    assert rows[0]["last_error"] == "STALE_QUOTE"


def test_scan_triggers_when_pnl_equals_target(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    seen_events: dict[str, object] = {}
    bus.subscribe("TP_POSITIONS_UPDATED", lambda payload: seen_events.__setitem__("positions", payload))

    provider = StubProvider(positions=[_position(mark_price=0.55, best_bid=0.55, cost_usdc=5.0, net_qty=10.0)])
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
