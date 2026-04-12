from __future__ import annotations

import numpy as np

from src.btc_auto.ml.models.bayesian_model import BayesianMLModel


def test_prior_is_half() -> None:
    model = BayesianMLModel()
    x = np.array([50.0, 0.0, 0.0, 0.0, 1.0], dtype=np.float32)
    assert abs(model.predict_proba(x) - 0.5) < 1e-6


def test_update_win_loss_shifts_prob() -> None:
    model = BayesianMLModel()
    x = np.array([20.0, 0.02, 0.01, -1.2, 2.0], dtype=np.float32)
    p0 = model.predict_proba(x)
    model.update(x, True)
    p1 = model.predict_proba(x)
    model.update(x, False)
    p2 = model.predict_proba(x)
    assert p1 > p0
    assert p2 < p1


def test_bucket_determinism() -> None:
    model = BayesianMLModel()
    x1 = np.array([20.0, 0.02, 0.01, -1.2, 2.0], dtype=np.float32)
    x2 = np.array([20.5, 0.03, 0.02, -1.1, 2.2], dtype=np.float32)

    p_before = model.predict_proba(x2)
    model.update(x1, True)
    p_after = model.predict_proba(x2)

    # Same bucket should observe the same posterior shift.
    assert p_after > p_before


def test_update_batch_parity_with_single_update_semantics() -> None:
    X = np.array(
        [
            [20.0, 0.02, 0.01, -1.2, 2.0],   # low|bull|pos|below|spike
            [21.0, 0.03, 0.02, -1.1, 1.6],   # same bucket
            [70.0, -0.02, -0.01, 1.2, 1.0],  # high|bear|neg|above|normal
            [50.0, 0.0, 0.0, 0.0, 1.0],      # mid|neutral|zero|middle|normal
        ],
        dtype=np.float64,
    )
    y = np.array([1, 0, 1, 0], dtype=np.int64)

    model_batch = BayesianMLModel()
    model_single = BayesianMLModel()

    model_batch.update_batch(X, y)
    for row, label in zip(X, y, strict=False):
        model_single.update(row, bool(label))

    batch_probs = model_batch.predict_proba_batch(X)
    single_probs = model_single.predict_proba_batch(X)
    assert batch_probs.dtype == np.float32
    np.testing.assert_allclose(batch_probs, single_probs, atol=1e-6)


def test_predict_proba_batch_dtype_boundary() -> None:
    model = BayesianMLModel()
    X = np.array(
        [
            [35.0, -0.001, -1e-6, -1.0, 1.49],
            [65.0, 0.001, 1e-6, 1.0, 1.5],
        ],
        dtype=np.float64,
    )
    probs = model.predict_proba_batch(X)
    assert probs.dtype == np.float32
    assert probs.shape == (2,)
    assert np.all(probs >= 0.0)
    assert np.all(probs <= 1.0)
