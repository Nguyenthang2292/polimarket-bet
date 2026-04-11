from __future__ import annotations

from pathlib import Path

import numpy as np

from src.btc_auto import MLConfig
from src.btc_auto.ml import FeatureVector
from src.btc_auto.ml.ml_signal_engine import MLSignalEngine


def _feature_vector() -> FeatureVector:
    values = np.linspace(0.1, 0.9, 32, dtype=np.float32)
    sequence = np.tile(values.reshape(1, -1), (20, 1))
    return FeatureVector(values=values, sequence=sequence, timestamp=__import__("datetime").datetime.now())


def test_cold_start_behavior(tmp_path: Path) -> None:
    cfg = MLConfig(enabled=True, model_dir=str(tmp_path / "models"))
    engine = MLSignalEngine(cfg)
    assert engine.load_models() is False
    result = engine.predict(_feature_vector())
    assert result.is_cold_start is True
    assert result.passes_gate is True


def test_online_update_trigger_by_batch(monkeypatch, tmp_path: Path) -> None:
    cfg = MLConfig(enabled=True, model_dir=str(tmp_path / "models"), online_update_batch_size=2)
    engine = MLSignalEngine(cfg)

    calls = {"count": 0}

    def _fake_start() -> None:
        calls["count"] += 1

    monkeypatch.setattr(engine, "_start_online_update_thread", _fake_start)
    fv = _feature_vector()
    engine.on_trade_result(fv, "UP", True)
    assert calls["count"] == 0
    engine.on_trade_result(fv, "UP", False)
    assert calls["count"] == 1


def test_predict_full_flow(monkeypatch, tmp_path: Path) -> None:
    cfg = MLConfig(enabled=True, model_dir=str(tmp_path / "models"), probability_threshold=0.6)
    engine = MLSignalEngine(cfg)
    engine._models_loaded = True

    monkeypatch.setattr(engine._xgb, "predict_proba", lambda _v: 0.8)
    monkeypatch.setattr(engine._lstm, "predict_proba", lambda _s: 0.7)
    monkeypatch.setattr(engine._bayesian, "predict_proba", lambda _v: 0.6)

    result = engine.predict(_feature_vector())
    assert result.is_cold_start is False
    assert result.passes_gate is True
    assert 0.6 <= result.probability <= 1.0


def test_predict_fail_soft_on_model_error(monkeypatch, tmp_path: Path) -> None:
    cfg = MLConfig(enabled=True, model_dir=str(tmp_path / "models"))
    engine = MLSignalEngine(cfg)
    engine._models_loaded = True

    monkeypatch.setattr(engine._xgb, "predict_proba", lambda _v: (_ for _ in ()).throw(RuntimeError("xgb fail")))
    monkeypatch.setattr(engine._lstm, "predict_proba", lambda _s: 0.7)
    monkeypatch.setattr(engine._bayesian, "predict_proba", lambda _v: 0.6)

    result = engine.predict(_feature_vector())
    assert 0.0 <= result.probability <= 1.0
