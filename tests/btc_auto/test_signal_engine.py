from __future__ import annotations

import asyncio
from types import SimpleNamespace

from src.btc_auto import BTCAutoConfig
from src.btc_auto.signal_engine import BTCSignalEngine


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
