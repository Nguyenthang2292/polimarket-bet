from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any, cast

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float32]


def _sigmoid(x: FloatArray) -> FloatArray:
    clipped = np.clip(x, np.float32(-35.0), np.float32(35.0))
    return (1.0 / (1.0 + np.exp(-clipped))).astype(np.float32)


def _as_float_array(value: Any) -> FloatArray | None:
    if value is None:
        return None
    return np.asarray(value, dtype=np.float32)


class XGBoostMLModel:
    def __init__(self) -> None:
        self._booster: Any | None = None
        self._weights: FloatArray | None = None
        self._bias: float = 0.0
        self._feature_mean: FloatArray | None = None
        self._feature_std: FloatArray | None = None
        self._backend = "fallback"
        self._xgb: Any | None = None
        try:
            import xgboost as xgb  # type: ignore[import-not-found,import-untyped]

            self._xgb = xgb
            self._backend = "xgboost"
        except Exception:
            self._xgb = None

    @property
    def backend(self) -> str:
        return self._backend

    def fit(self, X: npt.ArrayLike, y: npt.ArrayLike) -> None:
        x_arr = np.asarray(X, dtype=np.float32)
        y_arr = np.asarray(y, dtype=np.float32)
        if x_arr.size == 0 or y_arr.size == 0:
            return

        if self._xgb is not None:
            dtrain = self._xgb.DMatrix(x_arr, label=y_arr)
            params: dict[str, Any] = {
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

        self._fit_fallback(x_arr, y_arr, steps=300, lr=0.05)

    def predict_proba(self, features: npt.ArrayLike) -> float:
        x = np.asarray(features, dtype=np.float32).reshape(1, -1)
        if self._booster is not None and self._xgb is not None:
            prob = float(self._booster.predict(self._xgb.DMatrix(x))[0])
            return float(max(0.0, min(1.0, prob)))

        if self._weights is None:
            return 0.5
        x_norm = self._normalize_features(x)
        logits = (x_norm @ self._weights.reshape(-1, 1)).reshape(-1) + self._bias
        prob = float(_sigmoid(logits)[0])
        return float(max(0.0, min(1.0, prob)))

    def predict_proba_batch(self, X: npt.ArrayLike) -> FloatArray:
        x_arr = np.asarray(X, dtype=np.float32)
        if x_arr.size == 0:
            return np.array([], dtype=np.float32)
        if self._booster is not None and self._xgb is not None:
            probs = self._booster.predict(self._xgb.DMatrix(x_arr))
            return np.clip(np.asarray(probs, dtype=np.float32), 0.0, 1.0)
        if self._weights is None:
            return np.full((x_arr.shape[0],), 0.5, dtype=np.float32)
        x_norm = self._normalize_features(x_arr)
        logits = (x_norm @ self._weights.reshape(-1, 1)).reshape(-1) + self._bias
        return _sigmoid(logits).astype(np.float32)

    def update(self, X: npt.ArrayLike, y: npt.ArrayLike) -> None:
        x_arr = np.asarray(X, dtype=np.float32)
        y_arr = np.asarray(y, dtype=np.float32)
        if x_arr.size == 0 or y_arr.size == 0:
            return

        if self._booster is not None and self._xgb is not None:
            dtrain = self._xgb.DMatrix(x_arr, label=y_arr)
            params: dict[str, Any] = {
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

        self._fit_fallback(x_arr, y_arr, steps=40, lr=0.03)

    def _fit_fallback(self, X: FloatArray, y: FloatArray, *, steps: int, lr: float) -> None:
        self._update_normalization_stats(X)
        X_norm = self._normalize_features(X)

        n_features = X.shape[1]
        if self._weights is None or self._weights.shape[0] != n_features:
            self._weights = np.zeros(n_features, dtype=np.float32)
            self._bias = 0.0

        y = y.reshape(-1, 1)
        w = self._weights.reshape(-1, 1)
        b = float(self._bias)
        l2 = 1e-3
        grad_clip = 5.0
        weight_clip = 50.0
        bias_clip = 20.0
        for _ in range(max(1, int(steps))):
            logits = (X_norm @ w) + b
            preds = _sigmoid(logits)
            err = preds - y
            grad_w = ((X_norm.T @ err) / float(X_norm.shape[0])) + (l2 * w)
            grad_b = float(np.mean(err))
            grad_w = np.clip(grad_w, -grad_clip, grad_clip)
            grad_b = float(np.clip(grad_b, -grad_clip, grad_clip))
            w -= lr * grad_w
            b -= lr * grad_b
            w = np.clip(w, -weight_clip, weight_clip)
            b = float(np.clip(b, -bias_clip, bias_clip))

        self._weights = w.reshape(-1).astype(np.float32)
        self._bias = float(b)

    def _update_normalization_stats(self, X: FloatArray) -> None:
        mean = np.asarray(np.mean(X, axis=0, dtype=np.float32), dtype=np.float32).reshape(-1)
        std = np.asarray(np.std(X, axis=0, dtype=np.float32), dtype=np.float32).reshape(-1)
        std = np.where(std < 1e-6, 1.0, std).astype(np.float32)

        if self._feature_mean is None or self._feature_std is None or self._feature_mean.shape != mean.shape:
            self._feature_mean = mean
            self._feature_std = std
            return

        alpha = np.float32(0.2)
        self._feature_mean = ((1.0 - alpha) * self._feature_mean + (alpha * mean)).astype(np.float32)
        self._feature_std = ((1.0 - alpha) * self._feature_std + (alpha * std)).astype(np.float32)

    def _normalize_features(self, X: FloatArray) -> FloatArray:
        if self._feature_mean is None or self._feature_std is None:
            return X
        return (X - self._feature_mean) / self._feature_std

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "backend": self._backend,
            "has_booster": self._booster is not None,
            "booster": self._booster,
            "weights": self._weights,
            "bias": self._bias,
            "feature_mean": self._feature_mean,
            "feature_std": self._feature_std,
        }
        with path.open("wb") as fp:
            pickle.dump(payload, fp)

    def load(self, path: Path) -> None:
        with path.open("rb") as fp:
            payload = cast(dict[str, Any], pickle.load(fp))
        self._backend = str(payload.get("backend") or self._backend)
        self._booster = payload.get("booster")
        self._weights = _as_float_array(payload.get("weights"))
        self._bias = float(payload.get("bias") or 0.0)
        self._feature_mean = _as_float_array(payload.get("feature_mean"))
        self._feature_std = _as_float_array(payload.get("feature_std"))

        # Safety guard for legacy fallback checkpoints created before normalization
        # and gradient clipping. Those files can contain exploded weights that
        # saturate probabilities to ~0/1 and create false confidence.
        if self._backend == "fallback" and self._weights is not None:
            weights = np.asarray(self._weights, dtype=np.float32).reshape(-1)
            has_norm = self._feature_mean is not None and self._feature_std is not None
            exploded = float(np.max(np.abs(weights))) > 1e4
            if (not has_norm) or exploded:
                self._weights = None
                self._bias = 0.0
                self._feature_mean = None
                self._feature_std = None

