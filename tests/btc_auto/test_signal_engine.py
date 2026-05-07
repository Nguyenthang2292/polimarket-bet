from __future__ import annotations

import asyncio
from types import SimpleNamespace

from src.btc_auto import BTCAutoConfig
from src.btc_auto.signal_engine import (
    BTCSignalEngine,
    _close_exchange,
    _fallback_exchanges,
    _is_symbol_missing_error,
    _macd,
    _rsi,
    _symbol_variants,
)


def _fake_candles(count: int = 60) -> list[list[float]]:
    rows: list[list[float]] = []
    price = 100.0
    for idx in range(count):
        price += 0.5
        rows.append([idx, price - 0.2, price + 0.2, price - 0.3, price, 1000.0 + idx])
    return rows


def test_score_normalization_range_0_100(monkeypatch) -> None:
    config = BTCAutoConfig()
    engine = BTCSignalEngine(config=config, exchange_factory=lambda _name: None)

    async def _fake_fetch() -> list[list[float]]:
        return _fake_candles()

    monkeypatch.setattr(engine, "_fetch_ohlcv", _fake_fetch)
    monkeypatch.setattr(
        engine,
        "_build_votes",
        lambda _closes, _volumes: {
            "rsi": SimpleNamespace(direction=1, confidence=1.0, metric_value=20.0),
            "ema_cross": SimpleNamespace(direction=-1, confidence=0.8, metric_value=-0.02),
            "macd": SimpleNamespace(direction=1, confidence=0.7, metric_value=0.5),
            "volume": SimpleNamespace(direction=0, confidence=0.0, metric_value=1.2),
            "bollinger": SimpleNamespace(direction=-1, confidence=0.1, metric_value=110.0),
        },
    )

    result = asyncio.run(engine.get_signal())
    assert 0 <= result.score <= 100


def test_get_signal_exposes_latest_candles(monkeypatch) -> None:
    config = BTCAutoConfig()
    engine = BTCSignalEngine(config=config, exchange_factory=lambda _name: None)
    candles = _fake_candles()

    async def _fake_fetch() -> list[list[float]]:
        return candles

    monkeypatch.setattr(engine, "_fetch_ohlcv", _fake_fetch)

    asyncio.run(engine.get_signal())

    assert engine.latest_candles() == candles
    assert engine.latest_candles() is not candles


def test_direction_mapping_up_down_neutral(monkeypatch) -> None:
    config = BTCAutoConfig.from_mapping({"signal": {"score_threshold": 65}})
    engine = BTCSignalEngine(config=config, exchange_factory=lambda _name: None)

    async def _fake_fetch() -> list[list[float]]:
        return _fake_candles()

    monkeypatch.setattr(engine, "_fetch_ohlcv", _fake_fetch)

    monkeypatch.setattr(
        engine,
        "_build_votes",
        lambda _closes, _volumes: {
            "rsi": SimpleNamespace(direction=1, confidence=1.0, metric_value=10.0),
            "ema_cross": SimpleNamespace(direction=1, confidence=1.0, metric_value=0.03),
            "macd": SimpleNamespace(direction=1, confidence=1.0, metric_value=0.5),
            "volume": SimpleNamespace(direction=1, confidence=1.0, metric_value=2.0),
            "bollinger": SimpleNamespace(direction=1, confidence=1.0, metric_value=95.0),
        },
    )
    assert asyncio.run(engine.get_signal()).direction == "UP"

    monkeypatch.setattr(
        engine,
        "_build_votes",
        lambda _closes, _volumes: {
            "rsi": SimpleNamespace(direction=-1, confidence=1.0, metric_value=90.0),
            "ema_cross": SimpleNamespace(direction=-1, confidence=1.0, metric_value=-0.03),
            "macd": SimpleNamespace(direction=-1, confidence=1.0, metric_value=-0.5),
            "volume": SimpleNamespace(direction=-1, confidence=1.0, metric_value=2.0),
            "bollinger": SimpleNamespace(direction=-1, confidence=1.0, metric_value=105.0),
        },
    )
    assert asyncio.run(engine.get_signal()).direction == "DOWN"

    monkeypatch.setattr(
        engine,
        "_build_votes",
        lambda _closes, _volumes: {
            "rsi": SimpleNamespace(direction=0, confidence=0.0, metric_value=50.0),
            "ema_cross": SimpleNamespace(direction=0, confidence=0.0, metric_value=0.0),
            "macd": SimpleNamespace(direction=0, confidence=0.0, metric_value=0.0),
            "volume": SimpleNamespace(direction=0, confidence=0.0, metric_value=1.0),
            "bollinger": SimpleNamespace(direction=0, confidence=0.0, metric_value=100.0),
        },
    )
    assert asyncio.run(engine.get_signal()).direction == "NEUTRAL"


def test_preset_profile_weights_applied() -> None:
    config = BTCAutoConfig.from_mapping({"signal": {"preset_profile": "trend"}})
    assert config.signal.weights["ema_cross"] > config.signal.weights["volume"]
    assert abs(sum(config.signal.weights.values()) - 1.0) < 1e-6


def test_update_weights_hot_reload(monkeypatch) -> None:
    config = BTCAutoConfig()
    engine = BTCSignalEngine(config=config, exchange_factory=lambda _name: None)
    engine.update_weights(
        {
            "rsi": 100.0,
            "ema_cross": 0.0,
            "macd": 0.0,
            "volume": 0.0,
            "bollinger": 0.0,
        }
    )

    async def _fake_fetch() -> list[list[float]]:
        return _fake_candles()

    monkeypatch.setattr(engine, "_fetch_ohlcv", _fake_fetch)
    monkeypatch.setattr(
        engine,
        "_build_votes",
        lambda _closes, _volumes: {
            "rsi": SimpleNamespace(direction=1, confidence=1.0, metric_value=20.0),
            "ema_cross": SimpleNamespace(direction=-1, confidence=1.0, metric_value=-0.02),
            "macd": SimpleNamespace(direction=-1, confidence=1.0, metric_value=-0.3),
            "volume": SimpleNamespace(direction=-1, confidence=1.0, metric_value=2.0),
            "bollinger": SimpleNamespace(direction=-1, confidence=1.0, metric_value=110.0),
        },
    )
    result = asyncio.run(engine.get_signal())
    assert result.direction == "UP"


def test_rsi_flat_series_returns_midpoint() -> None:
    assert _rsi([100.0] * 20, period=14) == 50.0


def test_flat_candles_stay_neutral_with_all_indicator_weights_active() -> None:
    config = BTCAutoConfig.from_mapping(
        {
            "signal": {
                "preset_profile": "custom",
                "weights": {
                    "rsi": 20.0,
                    "ema_cross": 20.0,
                    "macd": 20.0,
                    "volume": 20.0,
                    "bollinger": 20.0,
                },
            }
        }
    )
    engine = BTCSignalEngine(config=config, exchange_factory=lambda _name: None)
    candles = [[idx, 100.0, 100.0, 100.0, 100.0, 1000.0] for idx in range(60)]

    result = engine.get_signal_from_candles(candles)

    assert result.direction == "NEUTRAL"
    assert result.score == 50
    assert result.breakdown["rsi"] == 0.0
    assert result.breakdown["ema_cross"] == 0.0
    assert result.breakdown["macd"] == 0.0
    assert result.breakdown["volume"] == 0.0
    assert result.breakdown["bollinger"] == 0.0


def test_symbol_override_precedence_over_config_symbol() -> None:
    requested_symbols: list[str] = []

    class _Exchange:
        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
            _ = (timeframe, limit)
            requested_symbols.append(symbol)
            return _fake_candles()

        async def close(self):
            return None

    config = BTCAutoConfig.from_mapping({"signal": {"symbol": "BTC/USDT"}})
    engine = BTCSignalEngine(
        config=config,
        exchange_factory=lambda _name: _Exchange(),
        symbol_override="ETH/USDT",
    )

    asyncio.run(engine.get_signal())
    assert requested_symbols == ["ETH/USDT"]


def test_multiple_engine_instances_with_different_symbols() -> None:
    requested_symbols: list[str] = []

    class _Exchange:
        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
            _ = (timeframe, limit)
            requested_symbols.append(symbol)
            return _fake_candles()

        async def close(self):
            return None

    config = BTCAutoConfig.from_mapping({"signal": {"symbol": "BTC/USDT"}})
    engine_eth = BTCSignalEngine(
        config=config,
        exchange_factory=lambda _name: _Exchange(),
        symbol_override="ETH/USDT",
    )
    engine_sol = BTCSignalEngine(
        config=config,
        exchange_factory=lambda _name: _Exchange(),
        symbol_override="SOL/USDT",
    )

    asyncio.run(engine_eth.get_signal())
    asyncio.run(engine_sol.get_signal())
    assert requested_symbols == ["ETH/USDT", "SOL/USDT"]


def test_backward_compat_without_symbol_override() -> None:
    requested_symbols: list[str] = []

    class _Exchange:
        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
            _ = (timeframe, limit)
            requested_symbols.append(symbol)
            return _fake_candles()

        async def close(self):
            return None

    config = BTCAutoConfig.from_mapping({"signal": {"symbol": "BTC/USDT"}})
    engine = BTCSignalEngine(
        config=config,
        exchange_factory=lambda _name: _Exchange(),
    )

    asyncio.run(engine.get_signal())
    assert requested_symbols == ["BTC/USDT"]


def test_fetch_ohlcv_fallback_to_symbol_variant_same_exchange() -> None:
    attempted: list[tuple[str, str]] = []

    class _Exchange:
        def __init__(self, exchange_name: str):
            self._exchange_name = exchange_name

        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
            _ = (timeframe, limit)
            attempted.append((self._exchange_name, symbol))
            if self._exchange_name == "binance" and symbol == "HYPE/USDT":
                raise RuntimeError("binance does not have market symbol HYPE/USDT")
            if self._exchange_name == "binance" and symbol == "HYPE/USD":
                return _fake_candles()
            raise RuntimeError("unexpected route")

        async def close(self):
            return None

    config = BTCAutoConfig.from_mapping({"signal": {"ccxt_exchange": "binance", "symbol": "HYPE/USDT"}})
    engine = BTCSignalEngine(
        config=config,
        exchange_factory=lambda exchange_name: _Exchange(exchange_name),
        symbol_override="HYPE/USDT",
    )

    result = asyncio.run(engine.get_signal())

    assert 0 <= result.score <= 100
    assert attempted[:2] == [("binance", "HYPE/USDT"), ("binance", "HYPE/USD")]


def test_fetch_ohlcv_fallback_to_other_exchange_when_symbol_missing() -> None:
    attempted: list[tuple[str, str]] = []

    class _Exchange:
        def __init__(self, exchange_name: str):
            self._exchange_name = exchange_name

        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
            _ = (timeframe, limit)
            attempted.append((self._exchange_name, symbol))
            if self._exchange_name == "binance":
                raise RuntimeError(f"binance does not have market symbol {symbol}")
            if self._exchange_name == "bybit" and symbol == "HYPE/USDT":
                return _fake_candles()
            raise RuntimeError("unexpected route")

        async def close(self):
            return None

    config = BTCAutoConfig.from_mapping({"signal": {"ccxt_exchange": "binance", "symbol": "HYPE/USDT"}})
    engine = BTCSignalEngine(
        config=config,
        exchange_factory=lambda exchange_name: _Exchange(exchange_name),
        symbol_override="HYPE/USDT",
    )

    result = asyncio.run(engine.get_signal())

    assert 0 <= result.score <= 100
    assert ("bybit", "HYPE/USDT") in attempted


def test_fetch_ohlcv_non_symbol_error_does_not_trigger_exchange_fallback() -> None:
    attempted: list[tuple[str, str]] = []

    class _Exchange:
        def __init__(self, exchange_name: str):
            self._exchange_name = exchange_name

        async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
            _ = (timeframe, limit)
            attempted.append((self._exchange_name, symbol))
            raise RuntimeError("timeout")

        async def close(self):
            return None

    config = BTCAutoConfig.from_mapping({"signal": {"ccxt_exchange": "binance", "symbol": "HYPE/USDT"}})
    engine = BTCSignalEngine(
        config=config,
        exchange_factory=lambda exchange_name: _Exchange(exchange_name),
        symbol_override="HYPE/USDT",
    )

    try:
        asyncio.run(engine.get_signal())
        assert False, "expected get_signal to raise"
    except RuntimeError as exc:
        assert "timeout" in str(exc).lower()

    assert all(exchange_name == "binance" for exchange_name, _ in attempted)


def test_engine_uses_equal_weights_when_config_weights_total_non_positive() -> None:
    cfg = BTCAutoConfig()
    cfg.signal.weights = {
        "rsi": 0.0,
        "ema_cross": 0.0,
        "macd": 0.0,
        "volume": 0.0,
        "bollinger": 0.0,
    }
    engine = BTCSignalEngine(config=cfg, exchange_factory=lambda _name: None)
    weights = engine._weights  # noqa: SLF001
    assert all(abs(value - 0.2) < 1e-9 for value in weights.values())


def test_get_signal_from_insufficient_candles_returns_neutral_reason() -> None:
    engine = BTCSignalEngine(config=BTCAutoConfig(), exchange_factory=lambda _name: None)
    result = engine.get_signal_from_candles([[0, 1, 1, 1, 1, 1]])
    assert result.direction == "NEUTRAL"
    assert result.breakdown["reason_insufficient_candles"] == 1.0


def test_on_trade_result_ignores_ml_errors() -> None:
    class _BrokenML:
        def on_trade_result(self, **_kwargs):  # noqa: ANN003
            raise RuntimeError("boom")

    engine = BTCSignalEngine(config=BTCAutoConfig(), exchange_factory=lambda _name: None, ml_signal_engine=_BrokenML())
    engine._latest_feature_vector = {"x": 1}  # noqa: SLF001
    engine.on_trade_result(won=True, signal_direction="UP")


def test_symbol_variants_and_fallback_exchange_helpers() -> None:
    assert _symbol_variants("BTC/USDT") == ["BTC/USDT", "BTC/USD", "BTC/USDC"]
    assert _symbol_variants("ETH/JPY") == ["ETH/JPY", "ETH/USDT", "ETH/USD", "ETH/USDC"]
    assert _fallback_exchanges("bybit", "HYPE")[0] == "okx"


def test_symbol_missing_error_matcher() -> None:
    assert _is_symbol_missing_error(RuntimeError("INVALID SYMBOL"))
    assert _is_symbol_missing_error(RuntimeError("exchange does not have market symbol BTC/USDT"))
    assert not _is_symbol_missing_error(RuntimeError("network timeout"))


def test_macd_short_series_returns_same_macd_and_signal() -> None:
    macd_line, signal_line = _macd([100.0, 101.0, 102.0], fast=12, slow=26, signal=9)
    assert macd_line == signal_line


def test_close_exchange_handles_sync_and_async_close_without_raising() -> None:
    class _SyncClose:
        def close(self) -> None:
            return None

    class _AsyncClose:
        async def close(self) -> None:
            return None

    asyncio.run(_close_exchange(_SyncClose()))
    asyncio.run(_close_exchange(_AsyncClose()))

