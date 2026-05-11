from __future__ import annotations

from typing import Any

import pytest

from src.hermes_orchestrator.data_collector import DataCollector
from src.multi_agent.live_control_client import LiveControlResult


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeAsyncClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = args, kwargs

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        _ = args

    async def get(self, url: str) -> _FakeResponse:
        if "alternative.me" in url:
            return _FakeResponse({"data": [{"value": "50", "value_classification": "Neutral"}]})
        return _FakeResponse({"bitcoin": {"usd": 100000.0}})


@pytest.mark.asyncio
async def test_market_context_tolerates_missing_coingecko_change(monkeypatch) -> None:
    monkeypatch.setattr("src.hermes_orchestrator.data_collector.httpx.AsyncClient", _FakeAsyncClient)

    ctx = await DataCollector(dynamo_reader=object())._collect_market_context()

    assert ctx.btc_price_usd == 100000.0
    assert ctx.btc_24h_change_pct == 0.0


class _FakeDynamo:
    def get_account_balance_allowance(self) -> dict[str, float]:
        return {"account_balance": 100.0}

    def get_open_positions(self) -> list[dict[str, str]]:
        return [{"token_id": "a"}, {"token_id": "b"}]


class _FakeLiveController:
    def __init__(self, result: LiveControlResult) -> None:
        self._result = result

    def status(self) -> LiveControlResult:
        return self._result


@pytest.mark.asyncio
async def test_live_trading_performance_maps_runtime_status_data() -> None:
    collector = DataCollector(
        dynamo_reader=_FakeDynamo(),
        target="live_trading",
        live_controller=_FakeLiveController(
            LiveControlResult(
                ok=True,
                message="[OK]",
                data={
                    "pnl_usdc": -3.5,
                    "trade_count": 7,
                    "win_rate": 0.42,
                    "drawdown_pct": 12.5,
                    "consecutive_losses": 3,
                    "open_orders_count": 4,
                },
            )
        ),
    )

    perf = await collector._collect_live_trading_performance()

    assert perf.agent_pnl_usdc == {"live_trading": -3.5}
    assert perf.agent_trade_counts == {"live_trading": 7}
    assert perf.agent_win_rates == {"live_trading": 0.42}
    assert perf.ensemble_drawdown_pct == 12.5
    assert perf.consecutive_losses == 3
    assert perf.open_positions_count == 4


@pytest.mark.asyncio
async def test_live_trading_performance_marks_unhealthy_runtime_as_emergency_signal() -> None:
    collector = DataCollector(
        dynamo_reader=_FakeDynamo(),
        target="live_trading",
        live_controller=_FakeLiveController(
            LiveControlResult(ok=False, message="socket missing", error_code="socket_missing")
        ),
    )

    perf = await collector._collect_live_trading_performance()

    assert perf.ensemble_drawdown_pct == 100.0
    assert perf.consecutive_losses == 1
