from __future__ import annotations

from src.btc_auto.strategies.models import StrategyDecision, StrategyState


def test_strategy_decision_creation() -> None:
    d = StrategyDecision(
        strategy="arb",
        direction="UP",
        outcome="YES",
        token_id="tok_123",
        price=0.48,
        amount_usdc=100.0,
        score=90,
        confidence=0.85,
        priority=1,
        reason="test arb",
        metadata={"edge": 0.02},
    )
    assert d.strategy == "arb"
    assert d.direction == "UP"
    assert d.outcome == "YES"
    assert d.token_id == "tok_123"
    assert d.price == 0.48
    assert d.amount_usdc == 100.0
    assert d.priority == 1
    assert d.metadata["edge"] == 0.02


def test_strategy_state_creation() -> None:
    s = StrategyState(
        strategy="pair_accumulator",
        market_id="mkt_1",
        active=True,
        data={"qty_yes": 10.0},
    )
    assert s.strategy == "pair_accumulator"
    assert s.market_id == "mkt_1"
    assert s.active is True
    assert s.data["qty_yes"] == 10.0
