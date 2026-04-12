from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any, cast

import numpy as np
import numpy.typing as npt

from src.btc_auto import MLConfig
from src.btc_auto.ml import FeatureVector, MLSignalResult
from src.btc_auto.ml.ensemble import WeightedEnsemble
from src.btc_auto.ml.models import BayesianMLModel, LSTMMLModel, XGBoostMLModel


_LOGGER = logging.getLogger(__name__)

Float32Array = npt.NDArray[np.float32]
Int8Array = npt.NDArray[np.int8]


@dataclass(slots=True)
class _TradeRecord:
    values: Float32Array
    sequence: Float32Array
    won: bool


class MLSignalEngine:
    def __init__(self, config: MLConfig) -> None:
        self._config = config
        # External model wrappers expose partially-typed ndarray generics in stubs;
        # store as Any to keep strict type checks focused on this orchestrator.
        self._xgb: Any = XGBoostMLModel()
        self._lstm: Any = LSTMMLModel(seq_len=config.sequence_length)
        self._lstm_enabled = self._lstm.backend == "torch"
        self._bayesian: Any = BayesianMLModel()
        self._ensemble = WeightedEnsemble(config.ensemble_weights)
        self._live_buffer: deque[_TradeRecord] = deque(maxlen=500)
        self._models_loaded = False
        self._last_error: str | None = None
        self._lock = threading.Lock()
        self._update_thread: threading.Thread | None = None

        if not self._lstm_enabled:
            _LOGGER.warning("PyTorch unavailable; LSTM model disabled, using XGBoost+Bayesian only")

    @property
    def models_loaded(self) -> bool:
        return self._models_loaded

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def load_models(self) -> bool:
        model_dir = Path(self._config.model_dir)
        xgb_path = model_dir / "xgboost.pkl"
        lstm_path = model_dir / "lstm_state.pt"
        bayes_path = model_dir / "bayesian_buckets.pkl"
        try:
            required_paths = [xgb_path, bayes_path]
            if self._lstm_enabled:
                required_paths.append(lstm_path)

            if any(not path.exists() for path in required_paths):
                self._models_loaded = False
                self._last_error = "missing model artifacts"
                _LOGGER.warning("ML models not loaded: %s", self._last_error)
                return False
            self._xgb.load(xgb_path)
            if self._lstm_enabled:
                self._lstm.load(lstm_path)
            self._bayesian.load(bayes_path)
            self._models_loaded = True
            self._last_error = None
            _LOGGER.info("ML models loaded successfully (lstm_enabled=%s)", self._lstm_enabled)
            return True
        except Exception as exc:
            self._models_loaded = False
            self._last_error = str(exc)
            _LOGGER.warning("ML models failed to load: %s", exc)
            return False

    def predict(self, feature_vector: FeatureVector) -> MLSignalResult:
        if not self._models_loaded:
            _LOGGER.debug("ML cold start: models are not loaded")
            return MLSignalResult(
                probability=0.5,
                xgb_prob=0.5,
                lstm_prob=0.5,
                bayesian_prob=0.5,
                passes_gate=True,
                is_cold_start=True,
            )

        total_t0 = perf_counter()
        feature_any = cast(Any, feature_vector)

        xgb_t0 = perf_counter()
        raw_values = feature_any.values
        raw_sequence = feature_any.sequence
        features_2d = np.asarray(raw_values, dtype=np.float32)
        sequence_3d = np.asarray(raw_sequence, dtype=np.float32)
        try:
            xgb_prob = float(self._xgb.predict_proba(features_2d))
        except Exception as exc:
            _LOGGER.warning("XGBoost predict failed; falling back to 0.5: %s", exc)
            self._last_error = f"xgboost_predict_failed: {exc}"
            xgb_prob = 0.5
        xgb_ms = (perf_counter() - xgb_t0) * 1000.0

        lstm_t0 = perf_counter()
        if self._lstm_enabled:
            try:
                lstm_prob = float(self._lstm.predict_proba(sequence_3d))
            except Exception as exc:
                _LOGGER.warning("LSTM predict failed; falling back to 0.5: %s", exc)
                self._last_error = f"lstm_predict_failed: {exc}"
                lstm_prob = 0.5
        else:
            lstm_prob = 0.5
        lstm_ms = (perf_counter() - lstm_t0) * 1000.0

        bayes_t0 = perf_counter()
        try:
            bayes_prob = float(self._bayesian.predict_proba(features_2d))
        except Exception as exc:
            _LOGGER.warning("Bayesian predict failed; falling back to 0.5: %s", exc)
            self._last_error = f"bayesian_predict_failed: {exc}"
            bayes_prob = 0.5
        bayes_ms = (perf_counter() - bayes_t0) * 1000.0

        result = self._ensemble.predict(
            xgb_prob=xgb_prob,
            lstm_prob=lstm_prob,
            bayesian_prob=bayes_prob,
            threshold=self._config.probability_threshold,
            is_cold_start=False,
        )
        total_ms = (perf_counter() - total_t0) * 1000.0
        _LOGGER.debug(
            "ML predict latency total=%.2fms xgb=%.2fms lstm=%.2fms bayes=%.2fms pass=%s prob=%.4f",
            total_ms,
            xgb_ms,
            lstm_ms,
            bayes_ms,
            result.passes_gate,
            result.probability,
        )
        return result

    def on_trade_result(
        self,
        feature_vector: FeatureVector,
        signal_direction: str,
        won: bool,
    ) -> None:
        _ = signal_direction
        feature_any = cast(Any, feature_vector)
        record = _TradeRecord(
            values=self._as_float32_vector(feature_any.values),
            sequence=self._as_float32_matrix(feature_any.sequence),
            won=bool(won),
        )

        self._bayesian.update(record.values, record.won)

        with self._lock:
            self._live_buffer.append(record)
            live_count = len(self._live_buffer)
            should_trigger = (live_count % int(self._config.online_update_batch_size)) == 0

        if should_trigger:
            _LOGGER.debug("ML online update triggered at trade_count=%s", live_count)
            self._start_online_update_thread()

    def _start_online_update_thread(self) -> None:
        thread = self._update_thread
        if thread is not None and thread.is_alive():
            return
        self._update_thread = threading.Thread(target=self._trigger_online_update, daemon=True, name="btc-ml-online-update")
        self._update_thread.start()

    def _trigger_online_update(self) -> None:
        _LOGGER.info("ML online update started")
        with self._lock:
            if not self._live_buffer:
                return
            records = tuple(self._live_buffer)
        live_values, live_sequences, live_labels = self._pack_live_records(records)

        try:
            X_hist, y_hist = self._load_backtester_window()
            if X_hist.size > 0:
                X_update = np.vstack([X_hist, live_values])
                y_update = np.concatenate([y_hist, live_labels])
            else:
                X_update = live_values
                y_update = live_labels

            self._xgb.update(X_update, y_update)
            if self._lstm_enabled:
                self._lstm.update(live_sequences, live_labels)

            model_dir = Path(self._config.model_dir)
            model_dir.mkdir(parents=True, exist_ok=True)
            self._xgb.save(model_dir / "xgboost.pkl")
            if self._lstm_enabled:
                self._lstm.save(model_dir / "lstm_state.pt")
            self._bayesian.save(model_dir / "bayesian_buckets.pkl")
            self._models_loaded = True
            self._last_error = None
            _LOGGER.info("ML online update success")
        except Exception as exc:
            self._last_error = str(exc)
            _LOGGER.warning("ML online update failed: %s", exc)

    def _load_backtester_window(self) -> tuple[Float32Array, Int8Array]:
        model_dir = Path(self._config.model_dir)
        parquet_path = model_dir / "backtester_data.parquet"
        if parquet_path.exists():
            try:
                import pandas as pd  # type: ignore[import-untyped]

                df = pd.read_parquet(parquet_path)
                feature_cols = [col for col in df.columns if str(col).startswith("feature_")]
                if not feature_cols:
                    return np.empty((0, 32), dtype=np.float32), np.empty((0,), dtype=np.int8)
                if len(df) > 5000:
                    df = df.iloc[-5000:]
                feature_frame = cast(Any, df[feature_cols])
                label_series = cast(Any, df["label"])
                x_values = np.asarray(feature_frame.to_numpy(), dtype=np.float32)
                y_values = np.asarray(label_series.to_numpy(), dtype=np.int8)
                return x_values, y_values
            except Exception:
                pass

        json_path = model_dir / "backtester_data.json"
        if json_path.exists():
            try:
                import json

                payload = json.loads(json_path.read_text(encoding="utf-8"))
                feature_cols = sorted([key for key in payload.keys() if str(key).startswith("feature_")], key=lambda item: int(str(item).split("_")[1]))
                x_values = np.column_stack([np.asarray(payload[name], dtype=np.float32) for name in feature_cols]).astype(np.float32)
                y_values = np.asarray(payload.get("label", []), dtype=np.int8)
                if x_values.shape[0] > 5000:
                    x_values = x_values[-5000:]
                    y_values = y_values[-5000:]
                return x_values, y_values
            except Exception:
                pass

        return np.empty((0, 32), dtype=np.float32), np.empty((0,), dtype=np.int8)

    @staticmethod
    def _as_float32_vector(values: Any) -> Float32Array:
        arr = np.asarray(values, dtype=np.float32).reshape(-1)
        if arr.flags.c_contiguous:
            return arr
        return np.ascontiguousarray(arr, dtype=np.float32)

    @staticmethod
    def _as_float32_matrix(values: Any) -> Float32Array:
        arr = np.asarray(values, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.flags.c_contiguous:
            return arr
        return np.ascontiguousarray(arr, dtype=np.float32)

    @staticmethod
    def _pack_live_records(records: tuple[_TradeRecord, ...]) -> tuple[Float32Array, Float32Array, Int8Array]:
        count = len(records)
        first_values = records[0].values
        first_sequence = records[0].sequence
        value_width = first_values.shape[0]
        seq_len, seq_width = first_sequence.shape

        values = np.empty((count, value_width), dtype=np.float32)
        sequences = np.empty((count, seq_len, seq_width), dtype=np.float32)
        labels = np.empty(count, dtype=np.int8)

        for idx, record in enumerate(records):
            row_values = record.values
            row_sequence = record.sequence
            if row_values.shape[0] != value_width or row_sequence.shape != (seq_len, seq_width):
                # Safety fallback for inconsistent live buffers.
                return (
                    np.asarray([item.values for item in records], dtype=np.float32),
                    np.asarray([item.sequence for item in records], dtype=np.float32),
                    np.asarray([1 if item.won else 0 for item in records], dtype=np.int8),
                )
            values[idx] = row_values
            sequences[idx] = row_sequence
            labels[idx] = 1 if record.won else 0

        return values, sequences, labels
