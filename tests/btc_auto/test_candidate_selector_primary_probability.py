from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import CandidateSelector, TradeOpportunity
from src.btc_auto.market_finder import Market


@dataclass(slots=True)
class _Engine:
    signal: SignalResult
    candles: list[list[float]]

    async def get_signal(self) -> SignalResult:
        return self.signal

    def latest_candles(self) -> list[list[float]]:
        return self.candles


def _candles_up(count: int = 80) -> list[list[float]]:
    base_ts = 1_715_000_000_000
    return [
        [base_ts + (idx * 60_000), 0.0, 0.0, 0.0, 100.0 + (idx * 0.08), 10.0]
        for idx in range(count)
    ]


def _market(*, strike_price: float | None) -> Market:
    return Market(
        market_id="m1",
        question="Will BTC be above 100 in the next 5 minute candle?",
        yes_price=0.45,
        no_price=0.55,
        yes_ratio_pct=45.0,
        liquidity=200.0,
        closes_at=datetime.now(timezone.utc) + timedelta(seconds=300),
        yes_token="yes-token",
        no_token="no-token",
        asset_code="BTC",
        ccxt_symbol="BTC/USDT",
        strike_price=strike_price,
        strike_source="test",
    )


def test_primary_probability_can_override_neutral_signal() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": False},
            "dca": {"enabled": False},
            "brownian_gate": {"enabled": False},
            "primary_probability": {
                "enabled": True,
                "min_observations": 20,
                "direction_threshold": 0.55,
                "dead_zone": 0.01,
                "min_edge_pp": 0.01,
                "min_margin_pp": 0.01,
                "min_ev_threshold": 0.0,
            },
        }
    )
    signal = SignalResult(
        direction="NEUTRAL",
        score=50,
        breakdown={"raw": 0.0},
        timestamp=datetime.now(timezone.utc),
    )
    engine = _Engine(signal=signal, candles=_candles_up())
    selector = CandidateSelector(config, signal_engine_factory=lambda _symbol: engine)

    result = asyncio.run(selector.select_best_opportunity([_market(strike_price=100.0)]))

    assert isinstance(result, TradeOpportunity)
    assert result.signal.direction == "UP"
    assert result.signal.breakdown["probability_source"] == "bayesian_posterior"
    assert float(result.signal.breakdown["primary_probability"]) > 0.5


def test_primary_probability_missing_strike_falls_back_to_signal() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": False},
            "dca": {"enabled": False},
            "brownian_gate": {"enabled": False},
            "primary_probability": {"enabled": True, "min_observations": 20},
        }
    )
    signal = SignalResult(
        direction="UP",
        score=70,
        breakdown={"raw": 0.7, "ml_probability": 0.9},
        timestamp=datetime.now(timezone.utc),
    )
    engine = _Engine(signal=signal, candles=_candles_up())
    selector = CandidateSelector(config, signal_engine_factory=lambda _symbol: engine)

    result = asyncio.run(selector.select_best_opportunity([_market(strike_price=None)]))

    assert isinstance(result, TradeOpportunity)
    assert result.signal.direction == "UP"
    assert result.signal.breakdown["primary_skip_reason"] == "missing_strike"

