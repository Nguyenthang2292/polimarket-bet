from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from types import SimpleNamespace

from src.btc_auto.executor import Position
from src.btc_auto.wallet_copy.decision import CopyTradeDecisionEngine, compute_copy_stake
from src.btc_auto.wallet_copy.models import WalletCopyConfig, NewPositionEvent, utc_now


class _FakeExecutor:
    def __init__(self, *, result: Position | None) -> None:
        self._result = result
        self.calls = 0

    async def place_order(self, market, signal, sizing_mode, session):
        _ = (market, signal, sizing_mode, session)
        self.calls += 1
        return self._result

class _FakeBalanceFetcher:
    def __init__(self, balances: dict[str, float | None] | None = None, *, should_raise: bool = False) -> None:
        self._balances = balances or {}
        self._should_raise = should_raise
        self.calls: list[str] = []

    async def get_usdc_balance(self, wallet_address: str) -> float | None:
        self.calls.append(wallet_address)
        if self._should_raise:
            raise RuntimeError("rpc down")
        return self._balances.get(wallet_address)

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


def test_sizing_proportional_happy_path() -> None:
    stake = compute_copy_stake(
        source_stake=100.0,
        source_bankroll=1000.0,
        our_bankroll=200.0,
        wallet_score=70.0,
        config=_config(),
    )
    assert stake == 20.0


def test_sizing_capped_by_max_single_bet() -> None:
    cfg = _config()
    cfg.sizing.max_single_bet_usdc = 12.0
    stake = compute_copy_stake(
        source_stake=1000.0,
        source_bankroll=1000.0,
        our_bankroll=9999.0,
        wallet_score=100.0,
        config=cfg,
    )
    assert stake == 12.0


def test_sizing_capped_by_bankroll() -> None:
    cfg = _config()
    cfg.sizing.max_single_bet_usdc = 500.0
    stake = compute_copy_stake(
        source_stake=1000.0,
        source_bankroll=1000.0,
        our_bankroll=20.0,
        wallet_score=100.0,
        config=cfg,
    )
    assert stake == 20.0


def test_sizing_ignores_wallet_score_in_formula() -> None:
    cfg = _config()
    low_score = compute_copy_stake(
        source_stake=50.0,
        source_bankroll=200.0,
        our_bankroll=80.0,
        wallet_score=10.0,
        config=cfg,
    )
    high_score = compute_copy_stake(
        source_stake=50.0,
        source_bankroll=200.0,
        our_bankroll=80.0,
        wallet_score=99.0,
        config=cfg,
    )
    assert low_score == high_score


def test_sizing_source_bankroll_zero_uses_min_bet() -> None:
    cfg = _config()
    cfg.sizing.min_bet_usdc = 1.5
    stake = compute_copy_stake(
        source_stake=100.0,
        source_bankroll=0.0,
        our_bankroll=40.0,
        wallet_score=75.0,
        config=cfg,
    )
    assert stake == 1.5


def test_sizing_logs_proportional_fields(caplog) -> None:
    with caplog.at_level(logging.INFO):
        compute_copy_stake(
            source_stake=25.0,
            source_bankroll=200.0,
            our_bankroll=80.0,
            wallet_score=82.0,
            config=_config(),
        )

    record = next(rec for rec in caplog.records if rec.msg == "wallet_copy_stake_computed")
    assert record.source_bankroll_usdc == 200.0
    assert record.position_pct_pct == 12.5
    assert record.our_bankroll_usdc == 80.0
    assert record.final_stake_usdc == 10.0
    assert record.source_position_pct_capped is False
    assert record.min_bet_override_applied is False


def test_sizing_logs_source_position_pct_capped_warning(caplog) -> None:
    with caplog.at_level(logging.INFO):
        stake = compute_copy_stake(
            source_stake=250.0,
            source_bankroll=100.0,
            our_bankroll=15.0,
            wallet_score=91.0,
            config=_config(),
        )

    assert stake == 15.0
    capped = next(rec for rec in caplog.records if rec.msg == "wallet_copy_source_position_pct_capped")
    assert capped.source_position_pct_pct_raw == 250.0
    assert capped.source_position_pct_pct_capped == 100.0
    summary = next(rec for rec in caplog.records if rec.msg == "wallet_copy_stake_computed")
    assert summary.source_position_pct_capped is True


def test_sizing_logs_min_bet_override_when_position_pct_tiny(caplog) -> None:
    with caplog.at_level(logging.INFO):
        stake = compute_copy_stake(
            source_stake=1.0,
            source_bankroll=1_000_000.0,
            our_bankroll=500.0,
            wallet_score=73.0,
            config=_config(),
        )

    assert stake == 1.0
    override = next(rec for rec in caplog.records if rec.msg == "wallet_copy_min_bet_override_applied")
    assert override.min_bet_usdc == 1.0
    summary = next(rec for rec in caplog.records if rec.msg == "wallet_copy_stake_computed")
    assert summary.min_bet_override_applied is True


def test_place_order_skip_when_source_balance_missing() -> None:
    executor = _FakeExecutor(result=None)
    fetcher = _FakeBalanceFetcher({"0xwallet": None, "0xfunder": 100.0})
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=_config(),
        balance_fetcher=fetcher,
        our_funder_address="0xfunder",
    )

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
        )
    )

    assert result is None
    assert executor.calls == 0


def test_place_order_skip_when_our_balance_missing() -> None:
    executor = _FakeExecutor(result=None)
    fetcher = _FakeBalanceFetcher({"0xwallet": 500.0, "0xfunder": None})
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=_config(),
        balance_fetcher=fetcher,
        our_funder_address="0xfunder",
    )

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
        )
    )

    assert result is None
    assert executor.calls == 0


def test_place_order_skip_when_insufficient_balance() -> None:
    executor = _FakeExecutor(result=None)
    fetcher = _FakeBalanceFetcher({"0xwallet": 1000.0, "0xfunder": 0.2})
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=_config(),
        balance_fetcher=fetcher,
        our_funder_address="0xfunder",
    )

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
        )
    )

    assert result is None
    assert executor.calls == 0


def test_place_order_skip_when_balance_fetcher_raises() -> None:
    executor = _FakeExecutor(result=None)
    fetcher = _FakeBalanceFetcher(should_raise=True)
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=_config(),
        balance_fetcher=fetcher,
        our_funder_address="0xfunder",
    )

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
        )
    )

    assert result is None
    assert executor.calls == 0


def test_place_order_proceeds_when_balance_exactly_matches_stake() -> None:
    position = Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=1.0,
        entry_price=0.62,
        closes_at=utc_now() + timedelta(hours=2),
        order_id="oid-exact",
        status="PENDING",
    )
    executor = _FakeExecutor(result=position)
    cfg = _config()
    cfg.sizing.max_single_bet_usdc = 30.0
    cfg.sizing.min_bet_usdc = 1.0
    fetcher = _FakeBalanceFetcher({"0xwallet": 1000.0, "0xfunder": 1.0})
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=cfg,
        balance_fetcher=fetcher,
        our_funder_address="0xfunder",
    )

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
        )
    )

    assert result is not None
    assert result.order_id == "oid-exact"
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
    fetcher = _FakeBalanceFetcher({"0xwallet": 1000.0, "0xfunder": 300.0})
    engine = CopyTradeDecisionEngine(
        executor=executor,
        config=_config(),
        balance_fetcher=fetcher,
        our_funder_address="0xfunder",
    )

    result = asyncio.run(
        engine.decide_and_execute(
            event=_event(),
            session=SimpleNamespace(capital_current=300.0),
        )
    )

    assert result is not None
    assert result.order_id == "oid-1"
