from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from src.btc_auto import BTCAutoConfig, MLConfig
from src.btc_auto.ml import FeatureVector
from src.btc_auto.ml.backtester import BTCBacktester
from src.btc_auto.ml.feature_builder import FeatureBuilder
from src.btc_auto.ml.ml_signal_engine import MLSignalEngine
from src.btc_auto.ml.trainer import BTCMLTrainer


class _FakeExchange:
    def __init__(self, rows: list[list[float]]) -> None:
        self._rows = rows
        self._served = False

    def fetch_ohlcv(self, _symbol, timeframe="1m", since=None, limit=1000):
        _ = (timeframe, since, limit)
        if self._served:
            return []
        self._served = True
        return self._rows

    def close(self):
        return None


def _rows(count: int = 320) -> list[list[float]]:
    out: list[list[float]] = []
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    price = 47000.0
    for idx in range(count):
        ts = int((now + timedelta(minutes=idx)).timestamp() * 1000)
        price += (1.5 if idx % 3 else -0.5)
        out.append([ts, price - 2.0, price + 4.0, price - 5.0, price, 1200.0 + idx])
    return out


def _feature_vector() -> FeatureVector:
    values = np.linspace(0.1, 0.9, 32, dtype=np.float32)
    sequence = np.tile(values.reshape(1, -1), (20, 1))
    return FeatureVector(values=values, sequence=sequence, timestamp=datetime.now(timezone.utc))


def test_backtester_trainer_load_predict_end_to_end(tmp_path: Path) -> None:
    cfg = BTCAutoConfig.from_mapping(
        {
            "signal": {
                "score_threshold": 55,
                "weights": {
                    "rsi": 10,
                    "ema_cross": 40,
                    "macd": 30,
                    "volume": 10,
                    "bollinger": 10,
                },
            },
            "ml": {
                "enabled": True,
                "model_dir": str(tmp_path / "btc_ml"),
                "probability_threshold": 0.6,
                "sequence_length": 20,
                "online_update_batch_size": 2,
            }
        }
    )

    rows = _rows(320)
    backtester = BTCBacktester(cfg, exchange_factory=lambda _name: _FakeExchange(rows))
    original = backtester._indicator_score_and_direction

    def _patched(values):
        score, _ = original(values)
        direction = np.where(np.arange(values.shape[0]) % 2 == 0, 1, -1).astype(np.int8)
        return score, direction

    backtester._indicator_score_and_direction = _patched  # type: ignore[method-assign]
    backtest_result = asyncio.run(backtester.run(months=1))

    trainer = BTCMLTrainer(cfg)
    metrics = asyncio.run(trainer.train_from_backtest(backtest_result))
    assert metrics.samples_train > 0
    assert metrics.samples_validation > 0

    engine = MLSignalEngine(cfg.ml)
    assert engine.load_models() is True

    feature_builder = FeatureBuilder(sequence_length=cfg.ml.sequence_length)
    fv = feature_builder.build(rows)
    result = engine.predict(fv)
    assert result.is_cold_start is False
    assert 0.0 <= result.probability <= 1.0


def test_online_update_integration_trigger(tmp_path: Path, monkeypatch) -> None:
    cfg = MLConfig(enabled=True, model_dir=str(tmp_path / "btc_ml"), online_update_batch_size=2)
    engine = MLSignalEngine(cfg)
    engine._models_loaded = True

    monkeypatch.setattr(engine, "_load_backtester_window", lambda: (np.zeros((4, 32), dtype=np.float32), np.array([0, 1, 0, 1], dtype=np.int8)))
    monkeypatch.setattr(engine._xgb, "update", lambda _x, _y: None)
    monkeypatch.setattr(engine._xgb, "save", lambda _p: None)
    monkeypatch.setattr(engine._bayesian, "save", lambda _p: None)
    monkeypatch.setattr(engine._lstm, "update", lambda _x, _y: None)
    monkeypatch.setattr(engine._lstm, "save", lambda _p: None)

    fv = _feature_vector()
    engine.on_trade_result(fv, "UP", True)
    engine.on_trade_result(fv, "UP", False)

    thread = engine._update_thread
    assert thread is not None
    thread.join(timeout=2.0)
    assert engine.last_error is None


def test_integration_one_model_failure_does_not_break_predict(tmp_path: Path, monkeypatch) -> None:
    cfg = MLConfig(enabled=True, model_dir=str(tmp_path / "btc_ml"))
    engine = MLSignalEngine(cfg)
    engine._models_loaded = True

    monkeypatch.setattr(engine._xgb, "predict_proba", lambda _v: (_ for _ in ()).throw(RuntimeError("xgb down")))
    monkeypatch.setattr(engine._bayesian, "predict_proba", lambda _v: 0.6)
    if engine._lstm_enabled:
        monkeypatch.setattr(engine._lstm, "predict_proba", lambda _s: 0.7)

    result = engine.predict(_feature_vector())
    assert 0.0 <= result.probability <= 1.0
