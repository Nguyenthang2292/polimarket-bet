from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.candidate_selector import ArbOpportunity, CandidateSelector, DCAOpportunity, TradeOpportunity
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
        breakdown={"raw": 0.5, "ml_probability": 0.99},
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

    def latest_candles(self) -> list[list[float]]:
        direction = str(getattr(self._result, "direction", "UP") if self._result is not None else "UP").upper()
        closes = [100.0 * (1.01**idx) for idx in range(6)]
        if direction == "DOWN":
            closes = list(reversed(closes))
        return [[float(idx), close, close, close, close, 10.0] for idx, close in enumerate(closes)]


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
        BTCAutoConfig.from_mapping({"brownian_gate": {"enabled": False}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(75, "UP")),
    )
    # yes_ratio_pct outside usual gate is still returned by selector.
    market = _market("ETH/USDT", market_id="m_eth", closes_in_sec=230, liquidity=100.0, yes_ratio_pct=95.0)

    best = asyncio.run(selector.select_best_opportunity([market]))

    assert best is not None
    assert best.market.yes_ratio_pct == 95.0


def test_selector_uses_clob_sell_price_for_ev_gate(monkeypatch) -> None:
    class _Response:
        def __init__(self, payload: dict[str, Any]) -> None:
            self.status_code = 200
            self._payload = payload

        def json(self) -> dict[str, Any]:
            return self._payload

    class _AsyncClient:
        calls: list[tuple[str, dict[str, Any] | None]] = []

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            _ = (args, kwargs)

        async def __aenter__(self) -> "_AsyncClient":
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            _ = (exc_type, exc, tb)

        async def get(self, url: str, *, params: dict[str, Any] | None = None) -> _Response:
            self.calls.append((url, params))
            if url.endswith("/fee-rate"):
                return _Response({"base_fee": 0})
            if url.endswith("/price"):
                return _Response({"price": "0.95"})
            return _Response({})

    monkeypatch.setattr("src.btc_auto.candidate_selector.httpx.AsyncClient", _AsyncClient)
    config = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": False},
            "dca": {"enabled": False},
            "longshot": {"enabled": False},
            "primary_probability": {"enabled": False},
            "bayesian_gate": {"enabled": False},
            "brownian_gate": {"enabled": False},
            "ev_gate": {"enabled": True, "min_ev_threshold": 0.0},
        }
    )
    signal = SignalResult(
        direction="UP",
        score=75,
        breakdown={"raw": 0.75, "ml_probability": 0.80},
        timestamp=datetime.now(timezone.utc),
    )
    selector = CandidateSelector(
        config,
        signal_engine_factory=lambda _symbol: _Engine(signal),
        clob_base_url="https://clob.test",
    )
    market = _market("BTC/USDT", market_id="m_ev_clob", closes_in_sec=230, liquidity=100.0, yes_ratio_pct=40.0)

    best = asyncio.run(selector.select_best_opportunity([market]))

    assert best is None
    snapshot = selector.last_symbol_signals[-1]
    assert snapshot["breakdown"]["entry_price"] == 0.95
    assert snapshot["breakdown"]["entry_price_source"] == "clob_price_sell"
    assert snapshot["breakdown"]["ev_passes"] == 0.0
    assert ("https://clob.test/price", {"token_id": "m_ev_clob-yes", "side": "SELL"}) in _AsyncClient.calls


def test_fusion_can_set_neutral_signal_without_primary_override_flag() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping(
            {
                "market_signal_layer": {
                    "mode": "fusion",
                    "allow_neutral_to_signal": True,
                    "allow_override_primary_probability": False,
                }
            }
        ),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    signal = _signal(50, "NEUTRAL")
    external = SimpleNamespace(
        fusion=SimpleNamespace(
            direction="UP",
            score=80.0,
            confidence=0.80,
            actionable=True,
        )
    )

    blocked = selector._apply_market_signal_policy(signal, external)

    assert blocked is False
    assert signal.direction == "UP"
    assert signal.score == 80
    assert signal.breakdown["external_block_reason"] == "fusion_set_direction"


def test_bm_as_primary_when_ml_cold_start() -> None:
    cold_signal = SignalResult(
        direction="UP",
        score=75,
        breakdown={"raw": 0.75},
        timestamp=datetime.now(timezone.utc),
    )
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping(
            {
                "arb": {"enabled": False},
                "dca": {"enabled": False},
                "brownian_gate": {
                    "enabled": True,
                    "min_bm_probability": 0.65,
                    "margin_of_safety": 0.85,
                    "min_btc_delta_pct": 0.001,
                },
            }
        ),
        signal_engine_factory=lambda _symbol: _Engine(cold_signal),
    )
    market = _market("BTC/USDT", market_id="m_bm", closes_in_sec=300, liquidity=120.0, yes_ratio_pct=60.0)

    best = asyncio.run(selector.select_best_opportunity([market]))

    assert isinstance(best, TradeOpportunity)
    assert best.signal.breakdown["probability_source"] == "brownian_motion"
    assert best.signal.breakdown["ml_probability"] == best.signal.breakdown["bm_probability"]
    assert best.signal.breakdown["bm_passes"] == 1.0


def test_bm_gate_blocks_misaligned_signal() -> None:
    down_candles_signal = SignalResult(
        direction="UP",
        score=75,
        breakdown={"raw": 0.75, "ml_probability": 0.99},
        timestamp=datetime.now(timezone.utc),
    )

    class _DownCandlesEngine(_Engine):
        def latest_candles(self) -> list[list[float]]:
            closes = [105.0, 104.0, 103.0, 102.0, 101.0, 100.0]
            return [[float(idx), close, close, close, close, 10.0] for idx, close in enumerate(closes)]

    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"arb": {"enabled": False}, "dca": {"enabled": False}}),
        signal_engine_factory=lambda _symbol: _DownCandlesEngine(down_candles_signal),
    )
    market = _market("BTC/USDT", market_id="m_bm_block", closes_in_sec=300, liquidity=120.0, yes_ratio_pct=60.0)

    best = asyncio.run(selector.select_best_opportunity([market]))

    assert best is None


def test_check_arb_fires_when_combined_below_threshold() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"arb": {"max_combined_price": 0.97, "min_edge_usdc": 0.01}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    market = _market("BTC/USDT", market_id="m_arb", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=44.0)
    market.no_price = 0.46

    arb = asyncio.run(selector._check_arb(market, fee_rate=0.01))

    assert arb is not None
    assert arb.combined_price == 0.90
    assert abs(arb.expected_profit_usdc - 0.08) < 1e-9


def test_check_arb_blocked_when_combined_at_threshold() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"arb": {"max_combined_price": 0.97}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    market = _market("BTC/USDT", market_id="m_arb", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=50.0)
    market.no_price = 0.47

    assert asyncio.run(selector._check_arb(market, fee_rate=0.0)) is None


def test_check_arb_blocked_when_profit_below_min_edge() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"arb": {"max_combined_price": 0.97, "min_edge_usdc": 0.05}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    market = _market("BTC/USDT", market_id="m_arb", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=47.0)
    market.no_price = 0.49

    assert asyncio.run(selector._check_arb(market, fee_rate=0.01)) is None


def test_check_arb_blocked_when_disabled() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"arb": {"enabled": False}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    market = _market("BTC/USDT", market_id="m_arb", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=44.0)
    market.no_price = 0.46

    assert asyncio.run(selector._check_arb(market, fee_rate=0.0)) is None


def test_check_arb_uses_clob_base_fee_formula() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"arb": {"max_combined_price": 0.97, "min_edge_usdc": 0.0}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    market = _market("BTC/USDT", market_id="m_arb_fee", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=45.0)
    market.no_price = 0.45

    arb = asyncio.run(selector._check_arb(market, fee_rate=1000))

    assert arb is not None
    assert arb.expected_profit_usdc == pytest.approx(0.0505)


def test_check_dca_fires_when_yes_price_below_threshold() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"dca": {"entry_price_threshold": 0.35}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    selector._read_dca_state = lambda _market_id, _side: _async_value(None)  # type: ignore[method-assign]
    market = _market("BTC/USDT", market_id="m_dca", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=30.0)

    dca = asyncio.run(selector._check_dca(market, fee_rate=0.02))

    assert dca is not None
    assert dca.side == "YES"
    assert dca.current_price == 0.30
    assert dca.existing_entries == 0


def test_check_dca_blocked_when_max_entries_reached() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"dca": {"entry_price_threshold": 0.35, "max_entries": 2}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    selector._read_dca_state = lambda _market_id, _side: _async_value(  # type: ignore[method-assign]
        {"entries": 2, "total_cost": 0.6, "total_size": 2.0}
    )
    market = _market("BTC/USDT", market_id="m_dca", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=30.0)

    assert asyncio.run(selector._check_dca(market, fee_rate=0.02)) is None


def test_check_dca_blocked_when_avg_cost_exceeds_limit() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"dca": {"entry_price_threshold": 0.35, "max_avg_cost": 0.50}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    selector._read_dca_state = lambda _market_id, _side: _async_value(  # type: ignore[method-assign]
        {"entries": 1, "total_cost": 0.6, "total_size": 1.0}
    )
    market = _market("BTC/USDT", market_id="m_dca", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=30.0)

    assert asyncio.run(selector._check_dca(market, fee_rate=0.02)) is None


def test_check_dca_blocked_when_disabled() -> None:
    selector = CandidateSelector(
        BTCAutoConfig.from_mapping({"dca": {"enabled": False}}),
        signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")),
    )
    market = _market("BTC/USDT", market_id="m_dca", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=30.0)

    assert asyncio.run(selector._check_dca(market, fee_rate=0.02)) is None


def test_ranker_prefers_arb_over_dca_and_momentum() -> None:
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")))
    market = _market("BTC/USDT", market_id="m_rank", closes_in_sec=240, liquidity=120.0)
    arb = ArbOpportunity(market, 0.45, 0.45, 0.90, 0.01, 0.08)
    dca = DCAOpportunity(market, "YES", 0.30, 0, 0.0, 0.02)
    momentum = TradeOpportunity("BTC/USDT", market, _signal(80, "UP"), 80)

    assert selector._rank_all([arb], [dca], [], [momentum]) is arb


def test_ranker_prefers_dca_over_momentum() -> None:
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")))
    market = _market("BTC/USDT", market_id="m_rank", closes_in_sec=240, liquidity=120.0)
    dca = DCAOpportunity(market, "YES", 0.30, 0, 0.0, 0.02)
    momentum = TradeOpportunity("BTC/USDT", market, _signal(80, "UP"), 80)

    assert selector._rank_all([], [dca], [], [momentum]) is dca


def test_ranker_falls_back_to_momentum() -> None:
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")))
    market = _market("BTC/USDT", market_id="m_rank", closes_in_sec=240, liquidity=120.0)
    momentum = TradeOpportunity("BTC/USDT", market, _signal(80, "UP"), 80)

    assert selector._rank_all([], [], [], [momentum]) is momentum


def test_ranker_returns_none_when_empty() -> None:
    selector = CandidateSelector(BTCAutoConfig(), signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")))

    assert selector._rank_all([], [], [], []) is None


def test_parallax_arb_spend_cap_applies_after_confirmed_fill() -> None:
    class _RealtimeFeed:
        async def get_snapshot(self, *_args: Any, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                best_ask_yes=0.45,
                best_ask_no=0.45,
                top_ask_depth_yes=10.0,
                top_ask_depth_no=10.0,
            )

    cfg = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": True, "max_combined_price": 0.98, "min_edge_usdc": 0.0},
            "parallax": {
                "window": {"market_window_seconds": 300},
                "arb": {
                    "enabled": True,
                    "target_edge": 0.01,
                    "max_spend_per_market_usdc": 2.0,
                    "max_taker_fill_usdc": 5.0,
                    "combined_ask_stop": 1.02,
                },
            },
        }
    )
    selector = CandidateSelector(cfg, signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")), realtime_feed=_RealtimeFeed())  # type: ignore[arg-type]
    market = _market("BTC/USDT", market_id="m_spend_cap", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=44.0)
    market.no_price = 0.46

    first = asyncio.run(selector._check_arb(market, fee_rate=0.0))
    assert first is not None
    selector.record_arb_fills(first, [SimpleNamespace(amount_usdc=2.0)])

    second = asyncio.run(selector._check_arb(market, fee_rate=0.0))
    assert second is None


def test_parallax_arb_hourly_loss_breaker_blocks_new_entries() -> None:
    class _RealtimeFeed:
        async def get_snapshot(self, *_args: Any, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                best_ask_yes=0.45,
                best_ask_no=0.45,
                top_ask_depth_yes=2.0,
                top_ask_depth_no=2.0,
            )

    cfg = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": True, "max_combined_price": 0.98, "min_edge_usdc": 0.0},
            "parallax": {
                "arb": {
                    "enabled": True,
                    "target_edge": 0.01,
                    "max_loss_per_hour_usdc": 1.0,
                    "max_spend_per_market_usdc": 25.0,
                    "max_taker_fill_usdc": 5.0,
                }
            },
        }
    )
    selector = CandidateSelector(cfg, signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")), realtime_feed=_RealtimeFeed())  # type: ignore[arg-type]
    selector.record_realized_pnl(
        market_id="m_loss",
        condition_id="cond_loss",
        strategy="parallax_arb",
        pnl_usdc=-2.0,
    )
    market = _market("BTC/USDT", market_id="m_loss", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=44.0)
    market.no_price = 0.46

    assert asyncio.run(selector._check_arb(market, fee_rate=0.0)) is None


def test_parallax_halted_market_resets_on_new_window() -> None:
    class _RealtimeFeed:
        def __init__(self) -> None:
            self._calls = 0

        async def get_snapshot(self, *_args: Any, **_kwargs: Any) -> Any:
            self._calls += 1
            if self._calls == 1:
                return SimpleNamespace(
                    best_ask_yes=0.60,
                    best_ask_no=0.60,
                    top_ask_depth_yes=2.0,
                    top_ask_depth_no=2.0,
                )
            return SimpleNamespace(
                best_ask_yes=0.45,
                best_ask_no=0.45,
                top_ask_depth_yes=2.0,
                top_ask_depth_no=2.0,
            )

    cfg = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": True, "max_combined_price": 0.98, "min_edge_usdc": 0.0},
            "parallax": {
                "window": {"market_window_seconds": 300},
                "arb": {"enabled": True, "combined_ask_stop": 1.02, "target_edge": 0.01},
            },
        }
    )
    selector = CandidateSelector(cfg, signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")), realtime_feed=_RealtimeFeed())  # type: ignore[arg-type]
    market = _market("BTC/USDT", market_id="m_halted", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=44.0)
    market.no_price = 0.46

    first = asyncio.run(selector._check_arb(market, fee_rate=0.0))
    assert first is None
    assert "m_halted" in selector._parallax_halted_markets

    selector._refresh_parallax_window_state(datetime.now(timezone.utc) + timedelta(seconds=301))
    second = asyncio.run(selector._check_arb(market, fee_rate=0.0))
    assert second is not None


def test_parallax_expected_profit_uses_depth_capped_shares() -> None:
    class _RealtimeFeed:
        async def get_snapshot(self, *_args: Any, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                best_ask_yes=0.45,
                best_ask_no=0.45,
                top_ask_depth_yes=2.0,
                top_ask_depth_no=2.0,
            )

    cfg = BTCAutoConfig.from_mapping(
        {
            "arb": {"enabled": True, "max_combined_price": 0.98, "min_edge_usdc": 0.0},
            "parallax": {
                "arb": {
                    "enabled": True,
                    "target_edge": 0.01,
                    "max_spend_per_market_usdc": 100.0,
                    "max_taker_fill_usdc": 100.0,
                }
            },
        }
    )
    selector = CandidateSelector(cfg, signal_engine_factory=lambda _symbol: _Engine(_signal(70, "UP")), realtime_feed=_RealtimeFeed())  # type: ignore[arg-type]
    market = _market("BTC/USDT", market_id="m_profit_depth", closes_in_sec=240, liquidity=120.0, yes_ratio_pct=44.0)
    market.no_price = 0.46

    arb = asyncio.run(selector._check_arb(market, fee_rate=0.0))
    assert arb is not None
    assert arb.max_shares == pytest.approx(2.0)
    assert arb.expected_profit_usdc == pytest.approx(0.2)


async def _async_value(value):
    return value
