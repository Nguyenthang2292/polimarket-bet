from __future__ import annotations

import pickle
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(slots=True)
class _BetaParams:
    alpha: float = 1.0
    beta: float = 1.0


class BayesianMLModel:
    def __init__(self) -> None:
        self._buckets: dict[str, _BetaParams] = {}

    def predict_proba(self, features: np.ndarray) -> float:
        row = self._as_float32_row(features)
        bucket = self._bucket_key(row)
        params = self._buckets.get(bucket, _BetaParams())
        denom = params.alpha + params.beta
        if denom <= 0:
            return 0.5
        return float(max(0.0, min(1.0, params.alpha / denom)))

    def predict_proba_batch(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=np.float32)
        if X.size == 0:
            return np.array([], dtype=np.float32)
        if X.ndim == 1:
            X = X.reshape(1, -1)

        keys = self._bucket_keys_batch(X)
        unique_keys, inverse = np.unique(keys, return_inverse=True)
        unique_probs = np.empty(unique_keys.shape[0], dtype=np.float32)
        for idx, key in enumerate(unique_keys):
            params = self._buckets.get(str(key), _BetaParams())
            denom = params.alpha + params.beta
            if denom <= 0:
                unique_probs[idx] = np.float32(0.5)
            else:
                unique_probs[idx] = np.float32(max(0.0, min(1.0, params.alpha / denom)))
        return unique_probs[inverse]

    def update(self, features: np.ndarray, won: bool) -> None:
        bucket = self._bucket_key(self._as_float32_row(features))
        params = self._buckets.setdefault(bucket, _BetaParams())
        if bool(won):
            params.alpha += 1.0
        else:
            params.beta += 1.0
        self._normalize_if_needed(params)

    def update_batch(self, X: np.ndarray, y: np.ndarray) -> None:
        X = np.asarray(X, dtype=np.float32)
        y = np.asarray(y, dtype=np.int8).reshape(-1)
        if X.size == 0 or y.size == 0:
            return
        if X.ndim == 1:
            X = X.reshape(1, -1)

        keys = self._bucket_keys_batch(X)
        limit = min(keys.shape[0], y.shape[0])
        for idx in range(limit):
            bucket = str(keys[idx])
            params = self._buckets.setdefault(bucket, _BetaParams())
            if bool(y[idx]):
                params.alpha += 1.0
            else:
                params.beta += 1.0
            self._normalize_if_needed(params)

    def _normalize_if_needed(self, params: _BetaParams) -> None:
        total = params.alpha + params.beta
        if total <= 1000.0:
            return
        scale = 100.0 / total
        params.alpha = max(1.0, params.alpha * scale)
        params.beta = max(1.0, params.beta * scale)

    def _bucket_key(self, features: np.ndarray) -> str:
        # Expected tabular order: [rsi, ema_delta, macd_hist, bb_position, volume_ratio, ...]
        rsi = float(features[0]) if features.size > 0 else 50.0
        ema_delta = float(features[1]) if features.size > 1 else 0.0
        macd_hist = float(features[2]) if features.size > 2 else 0.0
        bb_position = float(features[3]) if features.size > 3 else 0.0
        volume_ratio = float(features[4]) if features.size > 4 else 1.0

        if rsi < 35.0:
            rsi_state = "low"
        elif rsi > 65.0:
            rsi_state = "high"
        else:
            rsi_state = "mid"

        if ema_delta < -0.001:
            ema_state = "bear"
        elif ema_delta > 0.001:
            ema_state = "bull"
        else:
            ema_state = "neutral"

        if macd_hist < -1e-6:
            macd_state = "neg"
        elif macd_hist > 1e-6:
            macd_state = "pos"
        else:
            macd_state = "zero"

        if bb_position < -1.0:
            bb_state = "below"
        elif bb_position > 1.0:
            bb_state = "above"
        else:
            bb_state = "middle"

        volume_state = "spike" if volume_ratio >= 1.5 else "normal"

        return "|".join([rsi_state, ema_state, macd_state, bb_state, volume_state])

    @staticmethod
    def _as_float32_row(features: np.ndarray) -> np.ndarray:
        row = np.asarray(features, dtype=np.float32).reshape(-1)
        return row

    def _bucket_keys_batch(self, X: np.ndarray) -> np.ndarray:
        n = X.shape[0]
        if n == 0:
            return np.array([], dtype="<U1")

        rsi = X[:, 0] if X.shape[1] > 0 else np.full(n, np.float32(50.0), dtype=np.float32)
        ema_delta = X[:, 1] if X.shape[1] > 1 else np.zeros(n, dtype=np.float32)
        macd_hist = X[:, 2] if X.shape[1] > 2 else np.zeros(n, dtype=np.float32)
        bb_position = X[:, 3] if X.shape[1] > 3 else np.zeros(n, dtype=np.float32)
        volume_ratio = X[:, 4] if X.shape[1] > 4 else np.ones(n, dtype=np.float32)

        rsi_state = np.where(rsi < 35.0, "low", np.where(rsi > 65.0, "high", "mid"))
        ema_state = np.where(ema_delta < -0.001, "bear", np.where(ema_delta > 0.001, "bull", "neutral"))
        macd_state = np.where(macd_hist < -1e-6, "neg", np.where(macd_hist > 1e-6, "pos", "zero"))
        bb_state = np.where(bb_position < -1.0, "below", np.where(bb_position > 1.0, "above", "middle"))
        volume_state = np.where(volume_ratio >= 1.5, "spike", "normal")

        keys = np.char.add(rsi_state, "|")
        keys = np.char.add(keys, ema_state)
        keys = np.char.add(keys, "|")
        keys = np.char.add(keys, macd_state)
        keys = np.char.add(keys, "|")
        keys = np.char.add(keys, bb_state)
        keys = np.char.add(keys, "|")
        keys = np.char.add(keys, volume_state)
        return keys

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        serializable = {key: {"alpha": item.alpha, "beta": item.beta} for key, item in self._buckets.items()}
        with path.open("wb") as fp:
            pickle.dump(serializable, fp)

    def load(self, path: Path) -> None:
        with path.open("rb") as fp:
            payload = pickle.load(fp)
        buckets: dict[str, _BetaParams] = {}
        if isinstance(payload, dict):
            for key, value in payload.items():
                if not isinstance(value, dict):
                    continue
                alpha = float(value.get("alpha") or 1.0)
                beta = float(value.get("beta") or 1.0)
                buckets[str(key)] = _BetaParams(alpha=alpha, beta=beta)
        self._buckets = buckets
