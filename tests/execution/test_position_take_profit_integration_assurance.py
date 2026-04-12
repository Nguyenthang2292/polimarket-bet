from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, cast

import pytest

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


class FailThenSuccessExecutor:
    def __init__(self, fail_times: int = 1) -> None:
        self.fail_times = fail_times
        self.calls = 0

    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, position: WalletPosition, **kwargs: object) -> PositionCloseResult:
        self.calls += 1
        if self.calls <= self.fail_times:
            return PositionCloseResult(
                token_id=str(position.token_id),
                success=False,
                retry_count=self.calls,
                error="temporary timeout",
                idempotency_key=cast(str | None, kwargs.get("idempotency_key")),
                stale_quote_used=bool(kwargs.get("stale_quote_used")),
            )
        now_iso = datetime.now(timezone.utc).isoformat()
        return PositionCloseResult(
            token_id=str(position.token_id),
            success=True,
            retry_count=self.calls,
            status="MATCHED",
            idempotency_key=cast(str | None, kwargs.get("idempotency_key")),
            stale_quote_used=bool(kwargs.get("stale_quote_used")),
            t_submit_ack=now_iso,
            t_first_fill=now_iso,
            t_full_fill=now_iso,
        )


def _position(token_id: str, *, stale: bool = False) -> WalletPosition:
    return WalletPosition(
        token_id=token_id,
        market_id=f"m-{token_id}",
        condition_id=f"c-{token_id}",
        outcome="YES",
        question=f"Market {token_id}",
        net_qty=10.0,
        total_buy_qty=10.0,
        avg_entry_price=0.5,
        cost_usdc=5.0,
        mark_price=0.7,
        best_bid=0.7,
        best_ask=0.71,
        quote_age_seconds=12.0 if stale else 1.0,
        quote_is_stale=stale,
    )


def test_timeout_then_success_recovery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = StubProvider(positions=[_position("token-timeout")])
    executor = FailThenSuccessExecutor(fail_times=1)
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    runtime = cast(Any, service)._token_runtime["token-timeout"]
    runtime.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    cast(Any, service)._run_scan_cycle()
    runtime = cast(Any, service)._token_runtime["token-timeout"]

    assert executor.calls >= 2
    assert runtime.state == "DONE"


def test_stale_quote_trigger_is_counted_in_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    metrics_events: list[dict[str, Any]] = []
    bus.subscribe("TP_REALTIME_METRICS", lambda payload: metrics_events.append(payload))

    provider = StubProvider(positions=[_position("token-stale", stale=True)])
    executor = FailThenSuccessExecutor(fail_times=0)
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

    assert metrics_events, "Expected TP_REALTIME_METRICS event"
    assert float(metrics_events[-1].get("stale_quote_trigger_ratio") or 0.0) > 0.0


def test_reconnect_after_degraded_still_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    provider = StubProvider(positions=[_position("token-reconnect")])
    executor = FailThenSuccessExecutor(fail_times=2)
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )
    service.apply_config(degraded_alert_sec=5.0)

    cast(Any, service)._run_scan_cycle()
    runtime = cast(Any, service)._token_runtime["token-reconnect"]
    runtime.first_failure_at = runtime.first_failure_at - timedelta(seconds=6)
    runtime.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    cast(Any, service)._run_scan_cycle()
    runtime = cast(Any, service)._token_runtime["token-reconnect"]
    assert runtime.state == "DEGRADED_ALERTED"

    runtime.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    cast(Any, service)._run_scan_cycle()
    runtime = cast(Any, service)._token_runtime["token-reconnect"]

    assert runtime.state == "DONE"
