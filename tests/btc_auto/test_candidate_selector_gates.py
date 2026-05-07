from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta

import pytest

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import CandidateSelector
from src.btc_auto.market_finder import Market
from src.btc_auto.executor import BTCExecutor


@dataclass(slots=True)
class _SignalEngine:
    signal: SignalResult

    async def get_signal(self) -> SignalResult:
        return self.signal

    def latest_candles(self) -> list[list[float]]:
        closes = [100.0 * (1.01**idx) for idx in range(6)]
        if str(self.signal.direction).upper() == "DOWN":
            closes = list(reversed(closes))
        return [[float(idx), close, close, close, close, 10.0] for idx, close in enumerate(closes)]


@dataclass(slots=True)
class _Session:
    capital_current: float = 100.0
    session_id: str = "session-1"


def _signal(*, direction: str = "UP", score: int = 72) -> SignalResult:
    return SignalResult(
        direction=direction,  # type: ignore[arg-type]
        score=score,
        breakdown={
            "ml_probability": 0.99,
            "rsi_value": 32.0,
            "volume_value": 2.0,
        },
        timestamp=datetime.now(timezone.utc),
    )


def _market(market_id: str, yes_price: float, no_price: float, closes_at: datetime) -> Market:
    return Market(
        market_id=market_id,
        question=f"{market_id} question",
        yes_price=yes_price,
        no_price=no_price,
        yes_ratio_pct=yes_price * 100.0,
        liquidity=500.0,
        closes_at=closes_at,
        yes_token=f"yes-{market_id}",
        no_token=f"no-{market_id}",
        asset_code="BTC",
        ccxt_symbol="BTC/USDT",
    )


@pytest.mark.asyncio
async def test_candidate_selector_prefers_near_certainty_and_writes_bayes_outputs() -> None:
    config = BTCAutoConfig.from_mapping(
        {"enabled": True, "dca": {"enabled": False}, "brownian_gate": {"enabled": False}}
    )
    selector = CandidateSelector(
        config,
        signal_engine_factory=lambda _symbol: _SignalEngine(_signal()),
    )
    closes_at = datetime.now(timezone.utc) + timedelta(hours=1)
    markets = [
        _market("normal", 0.55, 0.45, closes_at),
        _market("near", 0.95, 0.05, closes_at),
    ]

    opportunity = await selector.select_best_opportunity(markets)

    assert opportunity is not None
    assert opportunity.market.market_id == "near"
    assert opportunity.priority_boost is True
    assert opportunity.signal.breakdown["posterior_probability"] > opportunity.signal.breakdown["ml_probability"]
    assert isinstance(opportunity.signal.breakdown["bayesian_evidence"], list)


@pytest.mark.asyncio
async def test_candidate_selector_blocks_longshot_markets() -> None:
    config = BTCAutoConfig.from_mapping(
        {"enabled": True, "dca": {"enabled": False}, "brownian_gate": {"enabled": False}}
    )
    selector = CandidateSelector(
        config,
        signal_engine_factory=lambda _symbol: _SignalEngine(_signal()),
    )
    closes_at = datetime.now(timezone.utc) + timedelta(hours=1)
    markets = [_market("trap", 0.04, 0.96, closes_at)]

    opportunity = await selector.select_best_opportunity(markets)

    assert opportunity is None


def test_executor_kelly_uses_posterior_probability_before_score() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "enabled": True,
            "sizing": {"mode": "kelly", "fixed_amount_usdc": 1.0, "kelly_fraction": 0.25, "max_single_bet_usdc": 100.0},
        }
    )
    executor = BTCExecutor(config=config)
    signal = SignalResult(
        direction="UP",
        score=5,
        breakdown={"posterior_probability": 0.80, "ml_probability": 0.55},
        timestamp=datetime.now(timezone.utc),
    )

    amount = executor._compute_order_amount(
        sizing_mode="kelly",
        signal=signal,
        session_capital=100.0,
        entry_price=0.50,
    )

    assert amount > 1.0
