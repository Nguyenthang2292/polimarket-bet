from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import time
from typing import Any, cast

import pytest

from src.execution.market_close_executor import PositionCloseResult
from src.execution.position_take_profit_service import PositionTakeProfitService, _TokenRuntime
from src.execution.wallet_position_provider import WalletPosition
from src.gui.event_bus import AppEventBus


@dataclass
class StubProvider:
    positions: list[WalletPosition]
    last_sync_error: str | None = None

    def sync_positions(self) -> list[WalletPosition]:
        return list(self.positions)


class RoundRobinExecutor:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.idempotency_keys: list[str | None] = []
        self._attempt_by_token: dict[str, int] = {}

    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, position: WalletPosition, **kwargs: object) -> PositionCloseResult:
        token_id = str(position.token_id)
        self.calls.append(token_id)
        self.idempotency_keys.append(cast(str | None, kwargs.get("idempotency_key")))
        attempt = self._attempt_by_token.get(token_id, 0) + 1
        self._attempt_by_token[token_id] = attempt

        if token_id == "token-1" and attempt == 1:
            return PositionCloseResult(
                token_id=token_id,
                success=False,
                retry_count=attempt,
                error="first attempt failure",
                idempotency_key=cast(str | None, kwargs.get("idempotency_key")),
            )

        now_iso = datetime.now(timezone.utc).isoformat()
        return PositionCloseResult(
            token_id=token_id,
            success=True,
            retry_count=attempt,
            status="MATCHED",
            idempotency_key=cast(str | None, kwargs.get("idempotency_key")),
            t_submit_ack=now_iso,
            t_first_fill=now_iso,
            t_full_fill=now_iso,
        )


class AlwaysFailExecutor:
    def __init__(self) -> None:
        self.calls = 0

    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, position: WalletPosition, **kwargs: object) -> PositionCloseResult:
        self.calls += 1
        return PositionCloseResult(
            token_id=str(position.token_id),
            success=False,
            retry_count=self.calls,
            error="network down",
            idempotency_key=cast(str | None, kwargs.get("idempotency_key")),
        )


class SlowSuccessExecutor:
    def __init__(self, delay_sec: float = 0.2) -> None:
        self.delay_sec = delay_sec
        self.calls = 0

    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, position: WalletPosition, **kwargs: object) -> PositionCloseResult:
        self.calls += 1
        time.sleep(self.delay_sec)
        now_iso = datetime.now(timezone.utc).isoformat()
        return PositionCloseResult(
            token_id=str(position.token_id),
            success=True,
            retry_count=1,
            status="MATCHED",
            idempotency_key=cast(str | None, kwargs.get("idempotency_key")),
            t_submit_ack=now_iso,
            t_first_fill=now_iso,
            t_full_fill=now_iso,
        )


def _position(token_id: str, *, mark_price: float = 0.7, cost_usdc: float = 5.0, net_qty: float = 10.0) -> WalletPosition:
    return WalletPosition(
        token_id=token_id,
        market_id=f"m-{token_id}",
        condition_id=f"c-{token_id}",
        outcome="YES",
        question=f"Question {token_id}",
        net_qty=net_qty,
        total_buy_qty=10.0,
        avg_entry_price=0.5,
        cost_usdc=cost_usdc,
        mark_price=mark_price,
        best_bid=mark_price,
        best_ask=mark_price + 0.01,
        quote_age_seconds=1.0,
        quote_is_stale=False,
    )


def test_round_robin_scheduler_attempts_each_token_once_per_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = StubProvider(
        positions=[
            _position("token-1", mark_price=0.6),
            _position("token-2", mark_price=0.6),
            _position("token-3", mark_price=0.6),
            _position("token-4", mark_price=0.6),
            _position("token-5", mark_price=0.6),
        ]
    )
    executor = RoundRobinExecutor()
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    assert executor.calls == ["token-1", "token-2", "token-3", "token-4", "token-5"]
    runtime = cast(Any, service)._token_runtime["token-1"]
    runtime.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    cast(Any, service)._run_scan_cycle()
    assert executor.calls == ["token-1", "token-2", "token-3", "token-4", "token-5", "token-1"]


def test_degraded_alert_transition_after_recovery_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    degraded_events: list[dict[str, Any]] = []
    bus.subscribe("TP_POSITION_DEGRADED", lambda payload: degraded_events.append(payload))

    provider = StubProvider(positions=[_position("token-err")])
    executor = AlwaysFailExecutor()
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
    runtime = cast(Any, service)._token_runtime["token-err"]
    runtime.first_failure_at = runtime.first_failure_at - timedelta(seconds=6)
    runtime.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    cast(Any, service)._run_scan_cycle()
    bus.drain()

    runtime = cast(Any, service)._token_runtime["token-err"]
    assert runtime.state == "DEGRADED_ALERTED"
    assert len(degraded_events) >= 1


def test_idempotency_key_is_stable_across_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = StubProvider(positions=[_position("token-1"), _position("token-2")])
    executor = RoundRobinExecutor()
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    runtime = cast(Any, service)._token_runtime["token-1"]
    runtime.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    cast(Any, service)._run_scan_cycle()

    token1_keys = [key for idx, key in enumerate(executor.idempotency_keys) if executor.calls[idx] == "token-1"]
    assert len(token1_keys) == 2
    assert token1_keys[0] is not None
    assert token1_keys[0] == token1_keys[1]


def test_async_fast_lane_scan_does_not_block_on_slow_close(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    provider = StubProvider(positions=[_position("token-slow")])
    executor = SlowSuccessExecutor(delay_sec=0.2)
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    started_at = time.perf_counter()
    cast(Any, service)._run_scan_cycle(async_dispatch=True)
    elapsed = time.perf_counter() - started_at
    service.stop()

    assert elapsed < 0.1


def test_latency_window_counts_unique_cycle_not_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    metrics_events: list[dict[str, Any]] = []
    bus.subscribe("TP_REALTIME_METRICS", lambda payload: metrics_events.append(payload))

    provider = StubProvider(positions=[_position("token-1")])
    executor = RoundRobinExecutor()
    service = PositionTakeProfitService(
        wallet_provider=provider,  # type: ignore[arg-type]
        close_executor=executor,  # type: ignore[arg-type]
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    cast(Any, service)._run_scan_cycle()
    runtime = cast(Any, service)._token_runtime["token-1"]
    runtime.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    cast(Any, service)._run_scan_cycle()
    bus.drain()

    assert metrics_events
    assert int(metrics_events[-1]["latency_windows"]["w60s"]["count"]) == 1


def test_sla_c_is_scored_by_full_fill_not_first_fill(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    service = PositionTakeProfitService(
        wallet_provider=StubProvider(positions=[]),  # type: ignore[arg-type]
        close_executor=RoundRobinExecutor(),  # type: ignore[arg-type]
        event_bus=AppEventBus(),
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    detected = datetime.now(timezone.utc)
    runtime = _TokenRuntime(
        token_id="token-latency",
        cycle_id=1,
        idempotency_key="token-latency:1",
        t_detected=detected,
    )
    cast(Any, service)._token_runtime["token-latency"] = runtime

    result = PositionCloseResult(
        token_id="token-latency",
        success=True,
        retry_count=1,
        status="MATCHED",
        t_submit_ack=(detected + timedelta(milliseconds=600)).isoformat(),
        t_first_fill=(detected + timedelta(milliseconds=900)).isoformat(),
        t_full_fill=(detected + timedelta(milliseconds=4200)).isoformat(),
    )
    cast(Any, service)._record_latency_sample(runtime, result, detected + timedelta(milliseconds=4200))
    window = cast(Any, service)._compute_window_metrics(detected + timedelta(milliseconds=4200), 60)

    assert float(window["sla_c_hit_ratio"]) == 0.0
