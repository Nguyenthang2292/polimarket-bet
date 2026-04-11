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
