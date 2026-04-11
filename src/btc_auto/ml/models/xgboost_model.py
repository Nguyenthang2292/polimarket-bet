from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import numpy as np


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -35.0, 35.0)))


class XGBoostMLModel:
    def __init__(self) -> None:
        self._booster: Any | None = None
        self._weights: np.ndarray | None = None
        self._bias: float = 0.0
        self._backend = "fallback"
        self._xgb: Any | None = None
        try:
            import xgboost as xgb  # type: ignore[import-untyped]

            self._xgb = xgb
            self._backend = "xgboost"
        except Exception:
            self._xgb = None

    @property
    def backend(self) -> str:
        return self._backend

    def fit(self, X: np.ndarray, y: np.ndarray) -> None:
        X = np.asarray(X, dtype=np.float32)
        y = np.asarray(y, dtype=np.float32)
        if X.size == 0 or y.size == 0:
            return

        if self._xgb is not None:
            dtrain = self._xgb.DMatrix(X, label=y)
            params = {
                "objective": "binary:logistic",
                "eval_metric": "logloss",
                "max_depth": 5,
                "eta": 0.05,
                "subsample": 0.8,
                "colsample_bytree": 0.8,
                "seed": 42,
            }
            self._booster = self._xgb.train(params=params, dtrain=dtrain, num_boost_round=300)
            return

        self._fit_fallback(X, y, steps=300, lr=0.05)

    def predict_proba(self, features: np.ndarray) -> float:
        x = np.asarray(features, dtype=np.float32).reshape(1, -1)
        if self._booster is not None and self._xgb is not None:
            prob = float(self._booster.predict(self._xgb.DMatrix(x))[0])
            return float(max(0.0, min(1.0, prob)))

        if self._weights is None:
            return 0.5
        logits = (x @ self._weights.reshape(-1, 1)).reshape(-1) + self._bias
        prob = float(_sigmoid(logits)[0])
        return float(max(0.0, min(1.0, prob)))

    def predict_proba_batch(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=np.float32)
        if X.size == 0:
            return np.array([], dtype=np.float32)
        if self._booster is not None and self._xgb is not None:
            probs = self._booster.predict(self._xgb.DMatrix(X))
            return np.clip(np.asarray(probs, dtype=np.float32), 0.0, 1.0)
        if self._weights is None:
            return np.full(X.shape[0], 0.5, dtype=np.float32)
        logits = (X @ self._weights.reshape(-1, 1)).reshape(-1) + self._bias
        return _sigmoid(logits).astype(np.float32)

    def update(self, X: np.ndarray, y: np.ndarray) -> None:
        X = np.asarray(X, dtype=np.float32)
        y = np.asarray(y, dtype=np.float32)
        if X.size == 0 or y.size == 0:
            return

        if self._booster is not None and self._xgb is not None:
            dtrain = self._xgb.DMatrix(X, label=y)
            params = {
                "objective": "binary:logistic",
                "eval_metric": "logloss",
                "max_depth": 5,
                "eta": 0.03,
                "subsample": 0.8,
                "colsample_bytree": 0.8,
                "seed": 42,
            }
            self._booster = self._xgb.train(
                params=params,
                dtrain=dtrain,
                num_boost_round=20,
                xgb_model=self._booster,
            )
            return

        self._fit_fallback(X, y, steps=40, lr=0.03)

    def _fit_fallback(self, X: np.ndarray, y: np.ndarray, *, steps: int, lr: float) -> None:
        n_features = X.shape[1]
        if self._weights is None or self._weights.shape[0] != n_features:
            self._weights = np.zeros(n_features, dtype=np.float32)
            self._bias = 0.0

        y = y.reshape(-1, 1)
        w = self._weights.reshape(-1, 1)
        b = float(self._bias)
        for _ in range(max(1, int(steps))):
            logits = (X @ w) + b
            preds = _sigmoid(logits)
            err = preds - y
            grad_w = (X.T @ err) / float(X.shape[0])
            grad_b = float(np.mean(err))
            w -= lr * grad_w
            b -= lr * grad_b

        self._weights = w.reshape(-1).astype(np.float32)
        self._bias = float(b)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "backend": self._backend,
            "has_booster": self._booster is not None,
            "booster": self._booster,
            "weights": self._weights,
            "bias": self._bias,
        }
        with path.open("wb") as fp:
            pickle.dump(payload, fp)

    def load(self, path: Path) -> None:
        with path.open("rb") as fp:
            payload = pickle.load(fp)
        self._backend = str(payload.get("backend") or self._backend)
        self._booster = payload.get("booster")
        self._weights = payload.get("weights")
        self._bias = float(payload.get("bias") or 0.0)
