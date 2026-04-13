from __future__ import annotations

import asyncio
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, cast
from uuid import uuid4

import numpy as np
import numpy.typing as npt

from src.btc_auto import BTCAutoConfig
from src.btc_auto.ml import TrainingMetrics
from src.btc_auto.ml.backtester import BacktestResult
from src.btc_auto.ml.ensemble import WeightedEnsemble
from src.btc_auto.ml.models import BayesianMLModel, LSTMMLModel, XGBoostMLModel


Float32Array = npt.NDArray[np.float32]
Int8Array = npt.NDArray[np.int8]
Int64Array = npt.NDArray[np.int64]


class BTCMLTrainer:
    def __init__(self, config: BTCAutoConfig) -> None:
        self._config = config
        # Model wrappers expose partially-typed ndarray signatures in stubs.
        self._xgb: Any = XGBoostMLModel()
        self._lstm: Any = LSTMMLModel(seq_len=config.ml.sequence_length)
        self._bayes: Any = BayesianMLModel()
        self._ensemble = WeightedEnsemble(config.ml.ensemble_weights)

    async def train_from_backtest(
        self,
        data: BacktestResult,
        progress_callback: Callable[[str, float], None] | None = None,
    ) -> TrainingMetrics:
        x_values, y_values = self._extract_xy(data.df)
        if x_values.shape[0] < 64:
            raise RuntimeError("Not enough samples to train ML models")

        n = x_values.shape[0]
        split = max(1, int(n * 0.8))
        x_train, y_train = x_values[:split], y_values[:split]

        if progress_callback:
            progress_callback("split", 0.05)

        await asyncio.to_thread(self._xgb.fit, x_train, y_train)
        if progress_callback:
            progress_callback("xgboost", 0.30)

        seq_all, seq_end_idx = self._build_sequences(x_values, seq_len=self._config.ml.sequence_length)
        if seq_all.shape[0] > 0:
            train_mask = seq_end_idx < split
            seq_train = seq_all[train_mask]
            y_seq_train = y_values[seq_end_idx[train_mask]]
            if seq_train.shape[0] > 0:
                # Lightweight CPU loop to keep training bounded.
                for _ in range(8):
                    await asyncio.to_thread(self._lstm.update, seq_train, y_seq_train)
        if progress_callback:
            progress_callback("lstm", 0.55)

        await asyncio.to_thread(self._bayes.update_batch, x_train, y_train)
        if progress_callback:
            progress_callback("bayesian", 0.70)

        metrics = await asyncio.to_thread(
            self._evaluate_precomputed,
            x_values,
            y_values,
            split,
            seq_all,
            seq_end_idx,
        )
        if progress_callback:
            progress_callback("evaluate", 0.90)

        model_dir = Path(self._config.ml.model_dir)
        model_dir.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(self._atomic_save_artifact, model_dir / "xgboost.pkl", self._xgb.save)
        await asyncio.to_thread(self._atomic_save_artifact, model_dir / "lstm_state.pt", self._lstm.save)
        await asyncio.to_thread(self._atomic_save_artifact, model_dir / "bayesian_buckets.pkl", self._bayes.save)
        if progress_callback:
            progress_callback("save", 1.0)

        return metrics

    def evaluate(self, data: BacktestResult) -> TrainingMetrics:
        """Evaluate all 3 models + ensemble on a BacktestResult."""
        x_values, y_values = self._extract_xy(data.df)
        split = max(1, int(x_values.shape[0] * 0.8))
        seq_all, seq_end_idx = self._build_sequences(x_values, seq_len=self._config.ml.sequence_length)
        return self._evaluate_precomputed(x_values, y_values, split, seq_all, seq_end_idx)

    def _evaluate_precomputed(
        self,
        x_values: Float32Array,
        y_values: Int8Array,
        split: int,
        seq_all: Float32Array,
        seq_end_idx: Int64Array,
    ) -> TrainingMetrics:
        val_rows: Int64Array = np.arange(split, x_values.shape[0], dtype=np.int64)
        if val_rows.size == 0:
            val_rows = np.arange(max(1, x_values.shape[0] - 1), x_values.shape[0], dtype=np.int64)

        y_val = y_values[val_rows]
        val_features = x_values[val_rows]
        xgb_probs = self._as_float32_vector(self._xgb.predict_proba_batch(val_features), val_rows.shape[0])
        bayes_probs = self._as_float32_vector(self._bayes.predict_proba_batch(val_features), val_rows.shape[0])

        seq_val_mask = (seq_end_idx >= val_rows[0]) & (seq_end_idx <= val_rows[-1])
        seq_val = seq_all[seq_val_mask]
        seq_val_end_idx = seq_end_idx[seq_val_mask]
        if seq_val.shape[0] > 0:
            seq_val_probs = self._as_float32_vector(self._lstm.predict_proba_batch(seq_val), seq_val.shape[0])
        else:
            seq_val_probs = np.array([], dtype=np.float32)

        lstm_probs = np.full(val_rows.shape[0], 0.5, dtype=np.float32)
        if seq_val_probs.size > 0:
            remap_idx = np.searchsorted(val_rows, seq_val_end_idx)
            in_range = remap_idx < val_rows.shape[0]
            if np.any(in_range):
                matched = in_range.copy()
                matched[in_range] = val_rows[remap_idx[in_range]] == seq_val_end_idx[in_range]
                if np.any(matched):
                    lstm_probs[remap_idx[matched]] = seq_val_probs[matched]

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
    def _extract_xy(df_like: Any) -> tuple[Float32Array, Int8Array]:
        if hasattr(df_like, "columns"):
            frame = df_like
            columns = list(frame.columns)
            feature_cols = [name for name in columns if str(name).startswith("feature_")]
            x_values = np.asarray(frame[feature_cols].to_numpy(), dtype=np.float32)
            y_values = np.asarray(frame["label"].to_numpy(), dtype=np.int8)
            return x_values, y_values

        if isinstance(df_like, dict):
            payload = cast(dict[str, Any], df_like)
            feature_cols = sorted(
                [name for name in payload.keys() if str(name).startswith("feature_")],
                key=lambda item: int(str(item).split("_")[1]),
            )
            x_values = np.column_stack([np.asarray(payload[name], dtype=np.float32) for name in feature_cols])
            y_values = np.asarray(payload["label"], dtype=np.int8)
            return x_values, y_values

        raise TypeError("Unsupported backtester data format")

    @staticmethod
    def _atomic_save_artifact(target_path: Path, save_fn: Callable[[Path], Any]) -> None:
        tmp_path = target_path.with_name(f"{target_path.name}.{uuid4().hex}.tmp")
        try:
            save_fn(tmp_path)
            os.replace(tmp_path, target_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _build_sequences(x_values: Float32Array, seq_len: int) -> tuple[Float32Array, Int64Array]:
        n = x_values.shape[0]
        seq_len = max(2, int(seq_len))
        if n < seq_len:
            return np.empty((0, seq_len, x_values.shape[1]), dtype=np.float32), np.array([], dtype=np.int64)

        try:
            windows = np.lib.stride_tricks.sliding_window_view(x_values, window_shape=seq_len, axis=0)
            if windows.ndim == 3:
                sequences = np.moveaxis(windows, 1, 2)
            else:
                sequences = windows
            if sequences.shape != (n - seq_len + 1, seq_len, x_values.shape[1]):
                raise RuntimeError("unexpected sliding-window shape")
            if not sequences.flags.c_contiguous:
                sequences = np.ascontiguousarray(sequences, dtype=np.float32)
            elif sequences.dtype != np.float32:
                sequences = sequences.astype(np.float32, copy=False)
        except Exception:
            sequences = np.empty((n - seq_len + 1, seq_len, x_values.shape[1]), dtype=np.float32)
            for start in range(0, n - seq_len + 1):
                end = start + seq_len
                sequences[start] = x_values[start:end]

        end_idx = np.arange(seq_len - 1, n, dtype=np.int64)
        return sequences, end_idx

    @staticmethod
    def _as_float32_vector(values: Any, expected_size: int) -> Float32Array:
        vector = np.asarray(values, dtype=np.float32).reshape(-1)
        if vector.shape[0] == expected_size:
            return vector
        if vector.shape[0] > expected_size:
            return vector[:expected_size]
        out = np.full(expected_size, 0.5, dtype=np.float32)
        if vector.shape[0] > 0:
            out[: vector.shape[0]] = vector
        return out

    @staticmethod
    def _accuracy(probs: Float32Array, y_true: Int8Array) -> float:
        if probs.size == 0 or y_true.size == 0:
            return 0.0
        pred: Int8Array = (probs >= 0.5).astype(np.int8)
        matches = np.asarray(pred == y_true, dtype=np.float64)
        return float(np.mean(matches))

    @staticmethod
    def _auc(probs: Float32Array, y_true: Int8Array) -> float:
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
