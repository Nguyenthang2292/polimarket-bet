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


def test_online_update_preserves_order_and_labels(monkeypatch, tmp_path: Path) -> None:
    cfg = MLConfig(enabled=True, model_dir=str(tmp_path / "models"), online_update_batch_size=99)
    engine = MLSignalEngine(cfg)
    engine._models_loaded = True

    calls: dict[str, np.ndarray] = {}

    def _capture_xgb(X: np.ndarray, y: np.ndarray) -> None:
        calls["xgb_X"] = np.asarray(X, dtype=np.float32)
        calls["xgb_y"] = np.asarray(y, dtype=np.int8)

    def _capture_lstm(X: np.ndarray, y: np.ndarray) -> None:
        calls["lstm_X"] = np.asarray(X, dtype=np.float32)
        calls["lstm_y"] = np.asarray(y, dtype=np.int8)

    monkeypatch.setattr(engine, "_load_backtester_window", lambda: (np.empty((0, 32), dtype=np.float32), np.empty((0,), dtype=np.int8)))
    monkeypatch.setattr(engine._xgb, "update", _capture_xgb)
    monkeypatch.setattr(engine._lstm, "update", _capture_lstm)
    monkeypatch.setattr(engine._xgb, "save", lambda _p: None)
    monkeypatch.setattr(engine._lstm, "save", lambda _p: None)
    monkeypatch.setattr(engine._bayesian, "save", lambda _p: None)

    fv_a = _feature_vector()
    fv_b = _feature_vector()
    fv_c = _feature_vector()
    fv_a.values = np.full(32, 0.1, dtype=np.float32)
    fv_b.values = np.full(32, 0.2, dtype=np.float32)
    fv_c.values = np.full(32, 0.3, dtype=np.float32)
    fv_a.sequence = np.tile(fv_a.values.reshape(1, -1), (20, 1))
    fv_b.sequence = np.tile(fv_b.values.reshape(1, -1), (20, 1))
    fv_c.sequence = np.tile(fv_c.values.reshape(1, -1), (20, 1))

    engine.on_trade_result(fv_a, "UP", True)
    engine.on_trade_result(fv_b, "UP", False)
    engine.on_trade_result(fv_c, "UP", True)
    engine._trigger_online_update()

    np.testing.assert_array_equal(calls["xgb_y"], np.array([1, 0, 1], dtype=np.int8))
    np.testing.assert_allclose(calls["xgb_X"][:, 0], np.array([0.1, 0.2, 0.3], dtype=np.float32), atol=0.0)
    if engine._lstm_enabled:
        np.testing.assert_array_equal(calls["lstm_y"], np.array([1, 0, 1], dtype=np.int8))
        np.testing.assert_allclose(calls["lstm_X"][:, 0, 0], np.array([0.1, 0.2, 0.3], dtype=np.float32), atol=0.0)
    else:
        assert "lstm_y" not in calls
        assert "lstm_X" not in calls
