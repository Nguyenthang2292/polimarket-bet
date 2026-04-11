from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

import numpy as np

from src.btc_auto import BTCAutoConfig
from src.btc_auto.ml import TrainingMetrics
from src.btc_auto.ml.backtester import BacktestResult
from src.btc_auto.ml.ensemble import WeightedEnsemble
from src.btc_auto.ml.models import BayesianMLModel, LSTMMLModel, XGBoostMLModel


class BTCMLTrainer:
    def __init__(self, config: BTCAutoConfig) -> None:
        self._config = config
        self._xgb = XGBoostMLModel()
        self._lstm = LSTMMLModel(seq_len=config.ml.sequence_length)
        self._bayes = BayesianMLModel()
        self._ensemble = WeightedEnsemble(config.ml.ensemble_weights)

    async def train_from_backtest(
        self,
        data: BacktestResult,
        progress_callback: Callable[[str, float], None] | None = None,
    ) -> TrainingMetrics:
        X, y = self._extract_xy(data.df)
        if X.shape[0] < 64:
            raise RuntimeError("Not enough samples to train ML models")

        n = X.shape[0]
        split = max(1, int(n * 0.8))
        X_train, y_train = X[:split], y[:split]
        X_val, y_val = X[split:], y[split:]

        if progress_callback:
            progress_callback("split", 0.05)

        await asyncio.to_thread(self._xgb.fit, X_train, y_train)
        if progress_callback:
            progress_callback("xgboost", 0.30)

        seq_all, seq_end_idx = self._build_sequences(X, seq_len=self._config.ml.sequence_length)
        if seq_all.shape[0] > 0:
            train_mask = seq_end_idx < split
            seq_train = seq_all[train_mask]
            y_seq_train = y[seq_end_idx[train_mask]]
            if seq_train.shape[0] > 0:
                # Lightweight CPU loop to keep training bounded.
                for _ in range(8):
                    await asyncio.to_thread(self._lstm.update, seq_train, y_seq_train)
        if progress_callback:
            progress_callback("lstm", 0.55)

        await asyncio.to_thread(self._bayes.update_batch, X_train, y_train)
        if progress_callback:
            progress_callback("bayesian", 0.70)

        metrics = await asyncio.to_thread(
            self.evaluate,
            {
                "X": X,
                "y": y,
                "split": split,
                "seq_all": seq_all,
                "seq_end_idx": seq_end_idx,
            },
        )
        if progress_callback:
            progress_callback("evaluate", 0.90)

        model_dir = Path(self._config.ml.model_dir)
        model_dir.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(self._xgb.save, model_dir / "xgboost.pkl")
        await asyncio.to_thread(self._lstm.save, model_dir / "lstm_state.pt")
        await asyncio.to_thread(self._bayes.save, model_dir / "bayesian_buckets.pkl")
        if progress_callback:
            progress_callback("save", 1.0)

        return metrics

    def evaluate(self, data: Any) -> TrainingMetrics:
        if isinstance(data, dict) and {"X", "y", "split", "seq_all", "seq_end_idx"}.issubset(data.keys()):
            X = np.asarray(data["X"], dtype=np.float32)
            y = np.asarray(data["y"], dtype=np.int8)
            split = int(data["split"])
            seq_all = np.asarray(data["seq_all"], dtype=np.float32)
            seq_end_idx = np.asarray(data["seq_end_idx"], dtype=np.int64)
        else:
            X, y = self._extract_xy(data)
            split = max(1, int(X.shape[0] * 0.8))
            seq_all, seq_end_idx = self._build_sequences(X, seq_len=self._config.ml.sequence_length)

        val_rows = np.arange(split, X.shape[0], dtype=np.int64)
        if val_rows.size == 0:
            val_rows = np.arange(max(1, X.shape[0] - 1), X.shape[0], dtype=np.int64)

        y_val = y[val_rows]
        xgb_probs = self._xgb.predict_proba_batch(X[val_rows])
        bayes_probs = self._bayes.predict_proba_batch(X[val_rows])

        seq_val_mask = np.isin(seq_end_idx, val_rows)
        seq_val = seq_all[seq_val_mask]
        seq_val_end_idx = seq_end_idx[seq_val_mask]
        seq_val_probs = self._lstm.predict_proba_batch(seq_val) if seq_val.shape[0] > 0 else np.array([], dtype=np.float32)

        lstm_probs = np.full(val_rows.shape[0], 0.5, dtype=np.float32)
        if seq_val_probs.size > 0:
            idx_map = {int(idx): pos for pos, idx in enumerate(val_rows)}
            for end_idx, prob in zip(seq_val_end_idx, seq_val_probs, strict=False):
                pos = idx_map.get(int(end_idx))
                if pos is not None:
                    lstm_probs[pos] = float(prob)

        ensemble_probs = (
            (self._config.ml.ensemble_weights.xgboost * xgb_probs)
            + (self._config.ml.ensemble_weights.lstm * lstm_probs)
            + (self._config.ml.ensemble_weights.bayesian * bayes_probs)
        ).astype(np.float32)

        return TrainingMetrics(
            xgb_accuracy=self._accuracy(xgb_probs, y_val),
            lstm_accuracy=self._accuracy(lstm_probs, y_val),
            bayesian_accuracy=self._accuracy(bayes_probs, y_val),
            ensemble_accuracy=self._accuracy(ensemble_probs, y_val),
            xgb_auc=self._auc(xgb_probs, y_val),
            lstm_auc=self._auc(lstm_probs, y_val),
            bayesian_auc=self._auc(bayes_probs, y_val),
            ensemble_auc=self._auc(ensemble_probs, y_val),
            samples_train=int(split),
            samples_validation=int(val_rows.shape[0]),
        )

    @staticmethod
    def _extract_xy(df_like: Any) -> tuple[np.ndarray, np.ndarray]:
        if hasattr(df_like, "columns"):
            columns = list(df_like.columns)
            feature_cols = [name for name in columns if str(name).startswith("feature_")]
            X = np.asarray(df_like[feature_cols].to_numpy(), dtype=np.float32)
            y = np.asarray(df_like["label"].to_numpy(), dtype=np.int8)
            return X, y

        if isinstance(df_like, dict):
            feature_cols = sorted([name for name in df_like.keys() if str(name).startswith("feature_")], key=lambda item: int(str(item).split("_")[1]))
            X = np.column_stack([np.asarray(df_like[name], dtype=np.float32) for name in feature_cols]).astype(np.float32)
            y = np.asarray(df_like["label"], dtype=np.int8)
            return X, y

        raise TypeError("Unsupported backtester data format")

    @staticmethod
    def _build_sequences(X: np.ndarray, seq_len: int) -> tuple[np.ndarray, np.ndarray]:
        n = X.shape[0]
        seq_len = max(2, int(seq_len))
        if n < seq_len:
            return np.empty((0, seq_len, X.shape[1]), dtype=np.float32), np.array([], dtype=np.int64)

        sequences = np.zeros((n - seq_len + 1, seq_len, X.shape[1]), dtype=np.float32)
        end_idx = np.zeros(n - seq_len + 1, dtype=np.int64)
        for start in range(0, n - seq_len + 1):
            end = start + seq_len
            sequences[start] = X[start:end]
            end_idx[start] = end - 1
        return sequences, end_idx

    @staticmethod
    def _accuracy(probs: np.ndarray, y_true: np.ndarray) -> float:
        if probs.size == 0 or y_true.size == 0:
            return 0.0
        pred = (probs >= 0.5).astype(np.int8)
        return float(np.mean((pred == y_true).astype(np.float64)))

    @staticmethod
    def _auc(probs: np.ndarray, y_true: np.ndarray) -> float:
        if probs.size == 0 or y_true.size == 0:
            return 0.5
        pos_mask = y_true == 1
        neg_mask = y_true == 0
        n_pos = int(np.sum(pos_mask))
        n_neg = int(np.sum(neg_mask))
        if n_pos == 0 or n_neg == 0:
            return 0.5
        order = np.argsort(probs)
        ranks = np.empty_like(order, dtype=np.float64)
        ranks[order] = np.arange(1, probs.shape[0] + 1, dtype=np.float64)
        sum_ranks_pos = float(np.sum(ranks[pos_mask]))
        auc = (sum_ranks_pos - (n_pos * (n_pos + 1) / 2.0)) / float(n_pos * n_neg)
        return float(max(0.0, min(1.0, auc)))

    @staticmethod
    def metrics_as_dict(metrics: TrainingMetrics) -> dict[str, float | int]:
        return asdict(metrics)
