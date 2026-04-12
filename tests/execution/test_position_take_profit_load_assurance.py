from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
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


class SuccessExecutor:
    def __init__(self) -> None:
        self.calls = 0

    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, position: WalletPosition, **kwargs: object) -> PositionCloseResult:
        self.calls += 1
        now_iso = datetime.now(timezone.utc).isoformat()
        return PositionCloseResult(
            token_id=str(position.token_id),
            success=True,
            retry_count=1,
            status="MATCHED",
            fill_size=float(position.net_qty),
            t_submit_ack=now_iso,
            t_first_fill=now_iso,
            t_full_fill=now_iso,
            idempotency_key=cast(str | None, kwargs.get("idempotency_key")),
            stale_quote_used=bool(kwargs.get("stale_quote_used")),
        )


def _position(token_id: str) -> WalletPosition:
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
        quote_age_seconds=1.0,
        quote_is_stale=False,
    )


@pytest.mark.parametrize("token_count", [1, 3, 5])
def test_synthetic_load_benchmark_for_concurrent_positions(
    monkeypatch: pytest.MonkeyPatch,
    token_count: int,
) -> None:
    monkeypatch.setattr("src.execution.position_take_profit_service.settings.paper_mode", False)

    bus = AppEventBus()
    metrics_events: list[dict[str, Any]] = []
    bus.subscribe("TP_REALTIME_METRICS", lambda payload: metrics_events.append(payload))

    positions = [_position(f"token-{idx+1}") for idx in range(token_count)]
    provider = StubProvider(positions=positions)
    executor = SuccessExecutor()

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

    assert executor.calls == token_count
    assert metrics_events, "Expected TP_REALTIME_METRICS payload"

    payload = metrics_events[-1]
    assert float(payload.get("tp_scan_cycle_ms") or 0.0) >= 0.0
    assert int(payload.get("tp_trigger_count") or 0) >= token_count
    assert int(payload.get("tp_close_success_count") or 0) >= token_count

    windows = cast(dict[str, Any], payload.get("latency_windows") or {})
    assert "w60s" in windows
    w60 = cast(dict[str, Any], windows.get("w60s") or {})
    assert int(w60.get("count") or 0) >= token_count
