from __future__ import annotations

from dataclasses import dataclass

from src.btc_auto import EnsembleWeights
from src.btc_auto.ml import MLSignalResult


@dataclass(slots=True)
class _ValidatedWeights:
    xgboost: float
    lstm: float
    bayesian: float


class WeightedEnsemble:
    def __init__(self, weights: EnsembleWeights) -> None:
        normalized = weights.normalized()
        total = normalized.xgboost + normalized.lstm + normalized.bayesian
        if abs(total - 1.0) > 1e-6:
            raise ValueError("Ensemble weights must sum to 1.0")
        self.weights = _ValidatedWeights(
            xgboost=normalized.xgboost,
            lstm=normalized.lstm,
            bayesian=normalized.bayesian,
        )

    def predict(
        self,
        xgb_prob: float,
        lstm_prob: float,
        bayesian_prob: float,
        threshold: float,
        *,
        is_cold_start: bool = False,
    ) -> MLSignalResult:
        probability = (
            (self.weights.xgboost * float(xgb_prob))
            + (self.weights.lstm * float(lstm_prob))
            + (self.weights.bayesian * float(bayesian_prob))
        )
        probability = max(0.0, min(1.0, probability))
        passes_gate = True if is_cold_start else probability >= float(threshold)
        return MLSignalResult(
            probability=probability,
            xgb_prob=max(0.0, min(1.0, float(xgb_prob))),
            lstm_prob=max(0.0, min(1.0, float(lstm_prob))),
            bayesian_prob=max(0.0, min(1.0, float(bayesian_prob))),
            passes_gate=passes_gate,
            is_cold_start=is_cold_start,
        )
