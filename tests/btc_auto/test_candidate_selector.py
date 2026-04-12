from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import CandidateSelector
from src.btc_auto.market_finder import Market


def _market(
    symbol: str,
    *,
    market_id: str,
    closes_in_sec: int,
    liquidity: float,
    yes_ratio_pct: float = 58.0,
) -> Market:
    now = datetime.now(timezone.utc)
    return Market(
        market_id=market_id,
        question=f"Will {symbol} be up or down in the next 5 minute candle?",
        yes_price=yes_ratio_pct / 100.0,
        no_price=1.0 - (yes_ratio_pct / 100.0),
        yes_ratio_pct=yes_ratio_pct,
        liquidity=liquidity,
        closes_at=now + timedelta(seconds=closes_in_sec),
        yes_token=f"{market_id}-yes",
        no_token=f"{market_id}-no",
        asset_code=symbol.split("/")[0],
        ccxt_symbol=symbol,
    )


def _signal(score: int, direction: str = "UP") -> SignalResult:
    return SignalResult(
        direction=direction,  # type: ignore[arg-type]
        score=score,
        breakdown={"raw": 0.5},
        timestamp=datetime.now(timezone.utc),
    )


class _Engine:
    def __init__(self, result: SignalResult | None = None, error: Exception | None = None):
        self._result = result
        self._error = error

    async def get_signal(self) -> SignalResult:
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def test_select_highest_score_candidate() -> None:
    engines = {
        "BTC/USDT": _Engine(_signal(61, "UP")),
        "ETH/USDT": _Engine(_signal(72, "UP")),
        "SOL/USDT": _Engine(_signal(68, "UP")),
    }
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: engines[symbol])
    markets = [
        _market("BTC/USDT", market_id="m_btc", closes_in_sec=240, liquidity=120.0),
        _market("ETH/USDT", market_id="m_eth", closes_in_sec=260, liquidity=120.0),
        _market("SOL/USDT", market_id="m_sol", closes_in_sec=250, liquidity=120.0),
    ]

    best = asyncio.run(selector.select_best_opportunity(markets))

    assert best is not None
    assert best.symbol == "ETH/USDT"
    assert best.score == 72


def test_tiebreak_closes_at_then_liquidity_then_symbol() -> None:
    now = datetime.now(timezone.utc)
    m_eth = Market(
        market_id="m_eth",
        question="Will ETH be up or down in the next 5 minute candle?",
        yes_price=0.58,
        no_price=0.42,
        yes_ratio_pct=58.0,
        liquidity=110.0,
        closes_at=now + timedelta(seconds=250),
        yes_token="eth_yes",
        no_token="eth_no",
        asset_code="ETH",
        ccxt_symbol="ETH/USDT",
    )
    m_sol = Market(
        market_id="m_sol",
        question="Will SOL be up or down in the next 5 minute candle?",
        yes_price=0.58,
        no_price=0.42,
        yes_ratio_pct=58.0,
        liquidity=130.0,
        closes_at=now + timedelta(seconds=250),
        yes_token="sol_yes",
        no_token="sol_no",
        asset_code="SOL",
        ccxt_symbol="SOL/USDT",
    )
    m_btc_earlier = Market(
        market_id="m_btc",
        question="Will BTC be up or down in the next 5 minute candle?",
        yes_price=0.58,
        no_price=0.42,
        yes_ratio_pct=58.0,
        liquidity=50.0,
        closes_at=now + timedelta(seconds=220),
        yes_token="btc_yes",
        no_token="btc_no",
        asset_code="BTC",
        ccxt_symbol="BTC/USDT",
    )

    engines = {
        "ETH/USDT": _Engine(_signal(70, "UP")),
        "SOL/USDT": _Engine(_signal(70, "UP")),
        "BTC/USDT": _Engine(_signal(70, "UP")),
    }
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: engines[symbol])

    best = asyncio.run(selector.select_best_opportunity([m_eth, m_sol, m_btc_earlier]))

    assert best is not None
    assert best.symbol == "BTC/USDT"


def test_neutral_candidates_are_filtered_out() -> None:
    engines = {
        "ETH/USDT": _Engine(_signal(50, "NEUTRAL")),
        "BTC/USDT": _Engine(_signal(68, "UP")),
    }
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: engines[symbol])

    best = asyncio.run(
        selector.select_best_opportunity(
            [
                _market("ETH/USDT", market_id="m_eth", closes_in_sec=220, liquidity=100.0),
                _market("BTC/USDT", market_id="m_btc", closes_in_sec=220, liquidity=100.0),
            ]
        )
    )

    assert best is not None
    assert best.symbol == "BTC/USDT"


def test_partial_ccxt_failure_skips_only_failed_symbol() -> None:
    engines = {
        "ETH/USDT": _Engine(error=RuntimeError("timeout")),
        "BTC/USDT": _Engine(_signal(66, "UP")),
    }
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: engines[symbol])

    best = asyncio.run(
        selector.select_best_opportunity(
            [
                _market("ETH/USDT", market_id="m_eth", closes_in_sec=220, liquidity=100.0),
                _market("BTC/USDT", market_id="m_btc", closes_in_sec=220, liquidity=100.0),
            ]
        )
    )

    assert best is not None
    assert best.symbol == "BTC/USDT"
    assert selector.last_ccxt_errors == 1


def test_all_symbol_fail_returns_none() -> None:
    engines = {
        "ETH/USDT": _Engine(error=RuntimeError("timeout")),
        "BTC/USDT": _Engine(error=RuntimeError("timeout")),
    }
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: engines[symbol])

    best = asyncio.run(
        selector.select_best_opportunity(
            [
                _market("ETH/USDT", market_id="m_eth", closes_in_sec=220, liquidity=100.0),
                _market("BTC/USDT", market_id="m_btc", closes_in_sec=220, liquidity=100.0),
            ]
        )
    )

    assert best is None
    assert selector.last_ccxt_errors == 2


def test_trade_opportunity_uses_market_yes_ratio_pct() -> None:
    selector = CandidateSelector(
        BTCAutoConfig(),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    market = _market("ETH/USDT", market_id="m_eth", closes_in_sec=230, liquidity=100.0, yes_ratio_pct=63.5)

    best = asyncio.run(selector.select_best_opportunity([market]))

    assert best is not None
    assert best.market.yes_ratio_pct == 63.5


def test_last_engines_populated_after_successful_signal() -> None:
    created_engines: dict[str, _Engine] = {
        "BTC/USDT": _Engine(_signal(68, "UP")),
        "ETH/USDT": _Engine(_signal(72, "UP")),
    }
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: created_engines[symbol])
    markets = [
        _market("BTC/USDT", market_id="m_btc", closes_in_sec=240, liquidity=120.0),
        _market("ETH/USDT", market_id="m_eth", closes_in_sec=260, liquidity=120.0),
    ]

    asyncio.run(selector.select_best_opportunity(markets))

    assert "BTC/USDT" in selector.last_engines
    assert "ETH/USDT" in selector.last_engines
    assert selector.last_engines["BTC/USDT"] is created_engines["BTC/USDT"]
    assert selector.last_engines["ETH/USDT"] is created_engines["ETH/USDT"]


def test_last_engines_reset_on_each_call() -> None:
    engines_a = {"BTC/USDT": _Engine(_signal(70, "UP")), "ETH/USDT": _Engine(_signal(72, "UP"))}
    engines_b = {"SOL/USDT": _Engine(_signal(75, "UP"))}

    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: (engines_a | engines_b)[symbol])

    asyncio.run(selector.select_best_opportunity([
        _market("BTC/USDT", market_id="m_btc", closes_in_sec=240, liquidity=120.0),
        _market("ETH/USDT", market_id="m_eth", closes_in_sec=260, liquidity=120.0),
    ]))
    assert "BTC/USDT" in selector.last_engines

    # Cycle thứ 2 chỉ có SOL — last_engines phải được reset, không giữ BTC/ETH cũ
    asyncio.run(selector.select_best_opportunity([
        _market("SOL/USDT", market_id="m_sol", closes_in_sec=230, liquidity=120.0),
    ]))
    assert "BTC/USDT" not in selector.last_engines
    assert "ETH/USDT" not in selector.last_engines
    assert "SOL/USDT" in selector.last_engines


def test_last_engines_excludes_failed_symbol() -> None:
    engines = {
        "ETH/USDT": _Engine(error=RuntimeError("timeout")),
        "BTC/USDT": _Engine(_signal(68, "UP")),
    }
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda symbol: engines[symbol])

    asyncio.run(selector.select_best_opportunity([
        _market("ETH/USDT", market_id="m_eth", closes_in_sec=220, liquidity=100.0),
        _market("BTC/USDT", market_id="m_btc", closes_in_sec=220, liquidity=100.0),
    ]))

    assert "ETH/USDT" not in selector.last_engines  # fetch lỗi → không được lưu
    assert "BTC/USDT" in selector.last_engines


def test_selector_does_not_apply_ratio_gate() -> None:
    selector = CandidateSelector(
        BTCAutoConfig(),
        signal_engine_factory=lambda _symbol: _Engine(_signal(75, "UP")),
    )
    # yes_ratio_pct outside usual gate is still returned by selector.
    market = _market("ETH/USDT", market_id="m_eth", closes_in_sec=230, liquidity=100.0, yes_ratio_pct=95.0)

    best = asyncio.run(selector.select_best_opportunity([market]))

    assert best is not None
    assert best.market.yes_ratio_pct == 95.0
