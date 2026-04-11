from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from src.btc_auto import EnsembleWeights, MLConfig


@dataclass(slots=True)
class FeatureVector:
    values: np.ndarray
    sequence: np.ndarray
    timestamp: datetime


@dataclass(slots=True)
class MLSignalResult:
    probability: float
    xgb_prob: float
    lstm_prob: float
    bayesian_prob: float
    passes_gate: bool
    is_cold_start: bool = False


@dataclass(slots=True)
class TrainingMetrics:
    xgb_accuracy: float
    lstm_accuracy: float
    bayesian_accuracy: float
    ensemble_accuracy: float
    xgb_auc: float
    lstm_auc: float
    bayesian_auc: float
    ensemble_auc: float
    samples_train: int
    samples_validation: int


__all__ = [
    "EnsembleWeights",
    "FeatureVector",
    "MLConfig",
    "MLSignalResult",
    "TrainingMetrics",
]
