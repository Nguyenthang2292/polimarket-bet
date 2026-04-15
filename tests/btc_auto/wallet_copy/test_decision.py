from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace

from src.btc_auto.executor import Position
from src.btc_auto.wallet_copy.decision import CopyTradeDecisionEngine, compute_copy_stake
from src.btc_auto.wallet_copy.models import WalletCopyConfig, NewPositionEvent, utc_now


class _FakeExecutor:
    def __init__(self, *, result: Position | None) -> None:
        self._result = result
        self._last_skip_info = {"code": "SKIP_TEST", "message": "skip"}
        self.calls = 0

    async def place_order(self, market, signal, sizing_mode, session):
        _ = (market, signal, sizing_mode, session)
        self.calls += 1
        return self._result

    def get_last_skip_info(self):
        return dict(self._last_skip_info)



def _config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping(
        {
            "sizing": {
                "base_copy_ratio": 0.05,
                "max_copy_ratio": 0.15,
                "max_single_bet_usdc": 30,
                "min_bet_usdc": 1,
            }
        }
    )


def _event(score: float = 80.0) -> NewPositionEvent:
    return NewPositionEvent(
        wallet_address="0xwallet",
        market_id="m1",
        token_id="t1",
        side="YES",
        size_usdc=1000.0,
        entry_price=0.62,
        detected_at=utc_now(),
        wallet_score=score,
        resolve_time=utc_now() + timedelta(hours=12),
    )


def test_sizing_score_70_uses_base_ratio() -> None:
    stake = compute_copy_stake(
        source_stake=1000.0,
        our_bankroll=9999.0,
        wallet_score=70.0,
        config=_config(),
    )
    assert stake == 30.0  # capped by max_single_bet_usdc


def test_sizing_score_100_uses_max_ratio() -> None:
    cfg = _config()
    cfg.sizing.max_single_bet_usdc = 200.0
    stake = compute_copy_stake(
        source_stake=1000.0,
        our_bankroll=9999.0,
        wallet_score=100.0,
        config=cfg,
    )
    assert stake == 150.0


def test_sizing_capped_by_bankroll() -> None:
    cfg = _config()
    cfg.sizing.max_single_bet_usdc = 500.0
    stake = compute_copy_stake(
        source_stake=1000.0,
        our_bankroll=20.0,
        wallet_score=100.0,
        config=cfg,
    )
    assert stake == 20.0


def test_sizing_capped_by_max_single_bet() -> None:
    cfg = _config()
    cfg.sizing.max_single_bet_usdc = 12.0
    stake = compute_copy_stake(
        source_stake=1000.0,
        our_bankroll=9999.0,
        wallet_score=100.0,
        config=cfg,
    )
    assert stake == 12.0


def test_place_order_skip_returns_none() -> None:
    executor = _FakeExecutor(result=None)
    engine = CopyTradeDecisionEngine(executor=executor, config=_config())

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
            bankroll=300.0,
        )
    )

    assert result is None
    assert executor.calls == 1


def test_place_order_success_returns_position() -> None:
    position = Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=10.0,
        entry_price=0.62,
        closes_at=utc_now() + timedelta(hours=2),
        order_id="oid-1",
        status="PENDING",
    )
    executor = _FakeExecutor(result=position)
    engine = CopyTradeDecisionEngine(executor=executor, config=_config())

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
            bankroll=300.0,
        )
    )

    assert result is not None
    assert result.order_id == "oid-1"
