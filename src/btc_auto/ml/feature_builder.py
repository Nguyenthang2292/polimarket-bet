from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence, cast

import numpy as np
import numpy.typing as npt

from src.btc_auto.ml import FeatureVector


Float32Array = npt.NDArray[np.float32]
Int64Array = npt.NDArray[np.int64]


@dataclass(slots=True)
class FeatureBatch:
    values: Float32Array
    timestamps: list[datetime]
    indices: Int64Array


class FeatureBuilder:
    def __init__(self, sequence_length: int = 20) -> None:
        self._sequence_length = max(5, int(sequence_length))

    @property
    def sequence_length(self) -> int:
        return self._sequence_length

    def build(self, candles: Sequence[Sequence[float]]) -> FeatureVector:
        min_required = max(26, self._sequence_length + 5)
        if len(candles) < min_required:
            raise ValueError(f"FeatureBuilder requires >= {min_required} candles")

        matrix, timestamps = self._compute_feature_matrix(candles)
        last_idx = matrix.shape[0] - 1
        values = cast(
            Float32Array,
            np.nan_to_num(matrix[last_idx], nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32, copy=False),
        )

        start = max(0, last_idx - self._sequence_length + 1)
        sequence = matrix[start : last_idx + 1]
        if sequence.shape[0] < self._sequence_length:
            pad_rows = self._sequence_length - sequence.shape[0]
            pad = np.zeros((pad_rows, matrix.shape[1]), dtype=np.float32)
            sequence = cast(Float32Array, np.vstack([pad, sequence]))
        sequence = np.nan_to_num(sequence, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32, copy=False)

        return FeatureVector(values=values, sequence=sequence, timestamp=timestamps[last_idx])

    def build_many(self, candles: Sequence[Sequence[float]]) -> FeatureBatch:
        if len(candles) < 26:
            return FeatureBatch(
                values=np.empty((0, 32), dtype=np.float32),
                timestamps=[],
                indices=np.array([], dtype=np.int64),
            )

        matrix, timestamps = self._compute_feature_matrix(candles)
        row_idx: Int64Array = np.arange(matrix.shape[0], dtype=np.int64)
        min_idx = max(20, self._sequence_length - 1)
        valid_mask = (~np.isnan(matrix).any(axis=1)) & (row_idx >= min_idx)
        indices = row_idx[valid_mask]
        if indices.size == 0:
            return FeatureBatch(values=np.empty((0, 32), dtype=np.float32), timestamps=[], indices=indices)

        values = np.nan_to_num(matrix[indices], nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32, copy=False)
        ts_list = [timestamps[int(idx)] for idx in indices]
        return FeatureBatch(values=values, timestamps=ts_list, indices=indices)

    def _compute_feature_matrix(self, candles: Sequence[Sequence[float]]) -> tuple[Float32Array, list[datetime]]:
        arr = np.asarray(candles, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] < 6:
            raise ValueError("Candles must have shape (n, >=6)")

        ts_raw = arr[:, 0]
        open_ = arr[:, 1].astype(np.float32, copy=False)
        high = arr[:, 2].astype(np.float32, copy=False)
        low = arr[:, 3].astype(np.float32, copy=False)
        close = arr[:, 4].astype(np.float32, copy=False)
        volume = arr[:, 5].astype(np.float32, copy=False)

        ts_seconds = np.where(ts_raw > 1e12, ts_raw / 1000.0, ts_raw).astype(np.float64)
        timestamps = [datetime.fromtimestamp(float(ts), tz=timezone.utc) for ts in ts_seconds]

        rsi14 = self._rsi(close, period=14)
        ema9 = self._ema(close, period=9)
        ema21 = self._ema(close, period=21)
        ema_delta = (ema9 - ema21) / (np.abs(ema21) + np.float32(1e-9))

        ema12 = self._ema(close, period=12)
        ema26 = self._ema(close, period=26)
        macd_line = ema12 - ema26
        macd_signal = self._ema(macd_line, period=9)
        macd_hist = macd_line - macd_signal

        bb_middle = self._rolling_mean(close, window=20)
        bb_std = self._rolling_std(close, window=20)
        bb_position = (close - bb_middle) / ((np.float32(2.0) * bb_std) + np.float32(1e-9))

        vol_ma20 = self._rolling_mean(volume, window=20)
        volume_ratio = volume / (vol_ma20 + np.float32(1e-9))

        return_1m = self._return(close, lag=1)
        return_5m = self._return(close, lag=5)
        return_15m = self._return(close, lag=15)

        ts_seconds_i64 = ts_seconds.astype(np.int64, copy=False)
        hour = np.mod(ts_seconds_i64 // 3600, 24).astype(np.float32)
        dow = np.mod((ts_seconds_i64 // 86400) + 3, 7).astype(np.float32)
        hour_rad = (np.float32(2.0) * np.pi * hour) / np.float32(24.0)
        dow_rad = (np.float32(2.0) * np.pi * dow) / np.float32(7.0)
        hour_sin = np.sin(hour_rad).astype(np.float32, copy=False)
        hour_cos = np.cos(hour_rad).astype(np.float32, copy=False)
        dow_sin = np.sin(dow_rad).astype(np.float32, copy=False)
        dow_cos = np.cos(dow_rad).astype(np.float32, copy=False)

        prev_close = np.roll(close, 1)
        prev_close[0] = close[0]
        tr = cast(
            Float32Array,
            np.maximum.reduce(
                [
                    high - low,
                    np.abs(high - prev_close),
                    np.abs(low - prev_close),
                ]
            ).astype(np.float32, copy=False),
        )
        atr_5 = self._rolling_mean(tr, window=5)

        upper = bb_middle + (np.float32(2.0) * bb_std)
        lower_band = bb_middle - (np.float32(2.0) * bb_std)
        bb_width = (upper - lower_band) / (np.abs(bb_middle) + np.float32(1e-9))

        span = (high - low) + np.float32(1e-9)
        body_ratio = np.abs(close - open_) / span
        upper_wick = (high - np.maximum(open_, close)) / span
        lower_wick = (np.minimum(open_, close) - low) / span

        base = np.column_stack([rsi14, ema_delta, macd_hist, bb_position, volume_ratio]).astype(np.float32, copy=False)
        lag1 = self._lag_matrix(base, lag=1)
        lag3 = self._lag_matrix(base, lag=3)
        lag5 = self._lag_matrix(base, lag=5)

        matrix = np.column_stack(
            [
                base,
                lag1,
                lag3,
                lag5,
                return_1m,
                return_5m,
                return_15m,
                hour_sin,
                hour_cos,
                dow_sin,
                dow_cos,
                atr_5,
                bb_width,
                body_ratio,
                upper_wick,
                lower_wick,
            ]
        ).astype(np.float32, copy=False)

        if matrix.shape[1] != 32:
            raise RuntimeError(f"Unexpected feature width: {matrix.shape[1]}")

        return matrix, timestamps

    @staticmethod
    def _to_datetime(raw_ts: float) -> datetime:
        ts = float(raw_ts)
        if ts > 1e12:
            ts = ts / 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)

    @staticmethod
    def _rolling_mean(values: Float32Array, window: int) -> Float32Array:
        out = np.full(values.shape[0], np.nan, dtype=np.float32)
        if values.shape[0] < window:
            return out
        csum = np.cumsum(np.insert(values, 0, np.float32(0.0)), dtype=np.float32)
        means = (csum[window:] - csum[:-window]) / float(window)
        out[window - 1 :] = means.astype(np.float32, copy=False)
        return out

    @staticmethod
    def _rolling_std(values: Float32Array, window: int) -> Float32Array:
        out = np.full(values.shape[0], np.nan, dtype=np.float32)
        if values.shape[0] < window:
            return out
        csum = np.cumsum(np.insert(values, 0, np.float32(0.0)), dtype=np.float32)
        csum2 = np.cumsum(np.insert(values * values, 0, np.float32(0.0)), dtype=np.float32)
        mean = (csum[window:] - csum[:-window]) / float(window)
        mean2 = (csum2[window:] - csum2[:-window]) / float(window)
        var = np.maximum(mean2 - (mean * mean), 0.0)
        out[window - 1 :] = np.sqrt(var).astype(np.float32, copy=False)
        return out

    @staticmethod
    def _ema(values: Float32Array, period: int) -> Float32Array:
        out = np.empty(values.shape[0], dtype=np.float32)
        if values.shape[0] == 0:
            return out
        alpha = np.float32(2.0 / (float(period) + 1.0))
        out[0] = values[0]
        for idx in range(1, values.shape[0]):
            out[idx] = (alpha * values[idx]) + ((np.float32(1.0) - alpha) * out[idx - 1])
        return out

    @staticmethod
    def _rsi(values: Float32Array, period: int = 14) -> Float32Array:
        n = values.shape[0]
        out = np.full(n, 50.0, dtype=np.float32)
        if n <= period:
            return out
        delta = np.diff(values, prepend=values[0])
        gain = np.maximum(delta, 0.0)
        loss = np.maximum(-delta, 0.0)

        gain_avg = FeatureBuilder._rolling_mean(gain, period)
        loss_avg = FeatureBuilder._rolling_mean(loss, period)
        rs = gain_avg / (loss_avg + np.float32(1e-9))
        rsi = np.float32(100.0) - (np.float32(100.0) / (np.float32(1.0) + rs))
        out[period:] = rsi[period:]
        return out

    @staticmethod
    def _return(values: Float32Array, lag: int) -> Float32Array:
        out = np.full(values.shape[0], np.nan, dtype=np.float32)
        if values.shape[0] <= lag:
            return out
        prev = np.roll(values, lag)
        prev[:lag] = np.nan
        out[lag:] = (values[lag:] - prev[lag:]) / (np.abs(prev[lag:]) + np.float32(1e-9))
        return out

    @staticmethod
    def _lag_matrix(matrix: Float32Array, lag: int) -> Float32Array:
        out = np.roll(matrix, lag, axis=0)
        out[:lag, :] = np.nan
        return out.astype(np.float32, copy=False)
