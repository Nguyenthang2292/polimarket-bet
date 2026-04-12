from __future__ import annotations

import numpy as np

from src.btc_auto import BTCAutoConfig
from src.btc_auto.ml.trainer import BTCMLTrainer


def _trainer() -> BTCMLTrainer:
    cfg = BTCAutoConfig.from_mapping({"ml": {"enabled": True, "sequence_length": 4}})
    return BTCMLTrainer(cfg)


def test_build_sequences_alignment_and_end_index() -> None:
    x_values = np.arange(48, dtype=np.float32).reshape(12, 4)
    seq, end_idx = BTCMLTrainer._build_sequences(x_values, seq_len=4)

    assert seq.shape == (9, 4, 4)
    assert end_idx.dtype == np.int64
    assert seq.dtype == np.float32
    np.testing.assert_array_equal(end_idx, np.arange(3, 12, dtype=np.int64))

    for start in range(seq.shape[0]):
        np.testing.assert_allclose(seq[start], x_values[start : start + 4], atol=0.0)


def test_extract_xy_dtype_boundaries_from_dict() -> None:
    payload = {
        "feature_1": np.array([1.0, 2.0, 3.0], dtype=np.float64),
        "feature_0": np.array([0.1, 0.2, 0.3], dtype=np.float64),
        "label": np.array([0, 1, 0], dtype=np.int64),
    }
    x_values, y_values = BTCMLTrainer._extract_xy(payload)
    assert x_values.dtype == np.float32
    assert y_values.dtype == np.int8
    assert x_values.shape == (3, 2)
    np.testing.assert_array_equal(y_values, np.array([0, 1, 0], dtype=np.int8))


def test_evaluate_sequence_remap_keeps_fallback_for_missing_rows() -> None:
    trainer = _trainer()

    # Validation rows are indices [4, 5, 6, 7], but LSTM sequence only maps to 5 and 7.
    x_values = np.arange(32, dtype=np.float32).reshape(8, 4)
    y_values = np.array([0, 1, 0, 1, 1, 0, 1, 0], dtype=np.int8)
    seq_all = np.zeros((2, 4, 4), dtype=np.float32)
    seq_end_idx = np.array([5, 7], dtype=np.int64)

    trainer._xgb.predict_proba_batch = lambda _x: np.array([0.2, 0.3, 0.4, 0.6], dtype=np.float32)  # type: ignore[method-assign]
    trainer._bayes.predict_proba_batch = lambda _x: np.array([0.6, 0.4, 0.2, 0.1], dtype=np.float32)  # type: ignore[method-assign]
    trainer._lstm.predict_proba_batch = lambda _s: np.array([0.9, 0.1], dtype=np.float32)  # type: ignore[method-assign]

    metrics = trainer._evaluate_precomputed(x_values, y_values, 4, seq_all, seq_end_idx)
    assert metrics.samples_validation == 4
    # If remap is wrong, fallback rows can become NaN/garbage and blow metrics out of [0,1].
    assert 0.0 <= metrics.lstm_accuracy <= 1.0
    assert 0.0 <= metrics.lstm_auc <= 1.0
