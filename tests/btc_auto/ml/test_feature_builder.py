from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from src.btc_auto.ml.feature_builder import FeatureBuilder


def _candles(count: int = 120) -> list[list[float]]:
    out: list[list[float]] = []
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    price = 43000.0
    for idx in range(count):
        ts = int((now + timedelta(minutes=idx)).timestamp() * 1000)
        price += (0.5 if idx % 2 == 0 else -0.2)
        high = price + 8.0
        low = price - 8.0
        open_ = price - 1.0
        close = price
        volume = 1000.0 + idx * 2.0
        out.append([ts, open_, high, low, close, volume])
    return out


def test_feature_shapes_values_and_sequence() -> None:
    builder = FeatureBuilder(sequence_length=20)
    fv = builder.build(_candles(120))
    assert fv.values.shape == (32,)
    assert fv.sequence.shape == (20, 32)
    assert fv.values.dtype == np.float32
    assert fv.sequence.dtype == np.float32
    assert np.isfinite(fv.values).all()
    assert np.isfinite(fv.sequence).all()


def test_build_many_has_valid_rows() -> None:
    builder = FeatureBuilder(sequence_length=20)
    batch = builder.build_many(_candles(140))
    assert batch.values.shape[1] == 32
    assert batch.indices.shape[0] == batch.values.shape[0]
    assert len(batch.timestamps) == batch.values.shape[0]
    assert batch.values.shape[0] > 0
    assert batch.values.dtype == np.float32
    assert batch.indices.dtype == np.int64


def test_lag_feature_alignment() -> None:
    builder = FeatureBuilder(sequence_length=20)
    batch = builder.build_many(_candles(160))
    assert batch.values.shape[0] > 10

    # Base indicator features are [0..4], lag-1 starts at [5..9].
    row = batch.values[5]
    prev_row = batch.values[4]
    assert np.allclose(row[5:10], prev_row[0:5], atol=1e-4)


def test_time_encoding_range() -> None:
    builder = FeatureBuilder(sequence_length=20)
    batch = builder.build_many(_candles(160))
    assert batch.values.shape[0] > 0

    # Time encodings at indices 23..26 are sin/cos and should remain in [-1, 1].
    time_slice = batch.values[:, 23:27]
    assert np.all(time_slice <= 1.000001)
    assert np.all(time_slice >= -1.000001)
