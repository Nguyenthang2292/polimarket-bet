from __future__ import annotations

from src.btc_auto import EnsembleWeights
from src.btc_auto.ml.ensemble import WeightedEnsemble


def test_probability_aggregation_and_threshold() -> None:
    ensemble = WeightedEnsemble(EnsembleWeights(xgboost=0.5, lstm=0.35, bayesian=0.15))
    result = ensemble.predict(xgb_prob=0.8, lstm_prob=0.6, bayesian_prob=0.4, threshold=0.6)
    assert abs(result.probability - ((0.5 * 0.8) + (0.35 * 0.6) + (0.15 * 0.4))) < 1e-6
    assert result.passes_gate is True


def test_cold_start_always_passes_gate() -> None:
    ensemble = WeightedEnsemble(EnsembleWeights(xgboost=0.5, lstm=0.35, bayesian=0.15))
    result = ensemble.predict(xgb_prob=0.1, lstm_prob=0.1, bayesian_prob=0.1, threshold=0.9, is_cold_start=True)
    assert result.is_cold_start is True
    assert result.passes_gate is True


def test_weights_validation() -> None:
    ensemble = WeightedEnsemble(EnsembleWeights(xgboost=20.0, lstm=20.0, bayesian=20.0))
    total = ensemble.weights.xgboost + ensemble.weights.lstm + ensemble.weights.bayesian
    assert abs(total - 1.0) < 1e-6
