from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.executor import BTCExecutor
from src.btc_auto.market_finder import Market


class _FakeTradesTable:
    def put_item(self, **_kwargs):
        return {}

    def update_item(self, **_kwargs):
        return {}


class _FakeCLOBClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.funder_address = "0xfunder"

    async def post_signed_order(self, payload):
        self.calls.append(dict(payload))
        return SimpleNamespace(success=True, order_id="order-1", error=None)

    async def cancel_all(self):
        return SimpleNamespace(success=True)


def _make_market() -> Market:
    return Market(
        market_id="m1",
        question="BTC up down 5 minute",
        yes_price=0.58,
        no_price=0.42,
        yes_ratio_pct=58.0,
        liquidity=200.0,
        closes_at=datetime.now(timezone.utc) + timedelta(minutes=4),
        yes_token="yes-token",
        no_token="no-token",
    )


def test_fixed_sizing() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"mode": "fixed", "fixed_amount_usdc": 12.0}})
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="fixed",
        signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
        session_capital=100.0,
        entry_price=0.58,
    )
    assert amount == 12.0


def test_kelly_sizing_positive() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "mode": "kelly",
                "fixed_amount_usdc": 10.0,
                "kelly_fraction": 0.5,
                "max_single_bet_usdc": 100.0,
            }
        }
    )
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=SignalResult(direction="UP", score=80, breakdown={}, timestamp=datetime.now(timezone.utc)),
        session_capital=200.0,
        entry_price=0.45,
    )
    assert amount > 10.0


def test_kelly_negative_fallback_fixed() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "sizing": {
                "mode": "kelly",
                "fixed_amount_usdc": 10.0,
                "kelly_fraction": 0.5,
                "max_single_bet_usdc": 100.0,
            }
        }
    )
    executor = BTCExecutor(config=config, trades_table=_FakeTradesTable())
    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=SignalResult(direction="DOWN", score=20, breakdown={}, timestamp=datetime.now(timezone.utc)),
        session_capital=200.0,
        entry_price=0.75,
    )
    assert amount == 10.0


def test_direction_to_outcome_mapping() -> None:
    config = BTCAutoConfig.from_mapping({"sizing": {"fixed_amount_usdc": 10.0}})
    fake_clob = _FakeCLOBClient()
    executor = BTCExecutor(config=config, clob_client=fake_clob, trades_table=_FakeTradesTable())
    market = _make_market()
    session = SimpleNamespace(capital_current=200.0)

    up_position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="UP", score=70, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )
    down_position = asyncio.run(
        executor.place_order(
            market=market,
            signal=SignalResult(direction="DOWN", score=30, breakdown={}, timestamp=datetime.now(timezone.utc)),
            sizing_mode="fixed",
            session=session,
        )
    )

    assert up_position.outcome == "YES"
    assert down_position.outcome == "NO"
