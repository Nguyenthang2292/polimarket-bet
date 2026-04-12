from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np

from src.btc_auto.ml.models.xgboost_model import XGBoostMLModel


def _force_fallback(model: XGBoostMLModel) -> None:
    model._xgb = None  # type: ignore[attr-defined]
    model._booster = None  # type: ignore[attr-defined]
    model._backend = "fallback"  # type: ignore[attr-defined]


def test_fallback_fit_keeps_weights_bounded() -> None:
    model = XGBoostMLModel()
    _force_fallback(model)

    rng = np.random.default_rng(42)
    X = rng.normal(0.0, 1.0, size=(3000, 32)).astype(np.float32)
    y = rng.integers(0, 2, size=(3000,), dtype=np.int8)

    model.fit(X, y)

    weights = model._weights  # type: ignore[attr-defined]
    assert weights is not None
    assert float(np.max(np.abs(weights))) <= 50.0

    probs = model.predict_proba_batch(X[:1000])
    assert probs.shape == (1000,)
    assert float(np.min(probs)) >= 0.0
    assert float(np.max(probs)) <= 1.0

    extreme_hi = int(np.sum(probs >= 0.999))
    extreme_lo = int(np.sum(probs <= 0.001))
    # Random labels should not lead to near-binary collapse on most rows.
    assert (extreme_hi + extreme_lo) < 200


def test_fallback_save_load_preserves_normalization_stats(tmp_path: Path) -> None:
    model = XGBoostMLModel()
    _force_fallback(model)

    rng = np.random.default_rng(7)
    X = rng.normal(1.0, 2.0, size=(1200, 32)).astype(np.float32)
    y = rng.integers(0, 2, size=(1200,), dtype=np.int8)

    model.fit(X, y)
    sample = X[0]
    p_before = float(model.predict_proba(sample))

    path = tmp_path / "xgb.pkl"
    model.save(path)

    loaded = XGBoostMLModel()
    _force_fallback(loaded)
    loaded.load(path)
    p_after = float(loaded.predict_proba(sample))

    assert abs(p_before - p_after) < 1e-6


def test_legacy_fallback_checkpoint_is_safely_neutralized(tmp_path: Path) -> None:
    path = tmp_path / "legacy_xgb.pkl"
    legacy_payload = {
        "backend": "fallback",
        "has_booster": False,
        "booster": None,
        "weights": np.full((32,), 4.0e8, dtype=np.float32),
        "bias": 0.0,
        # feature_mean / feature_std intentionally missing (legacy format)
    }
    with path.open("wb") as fp:
        pickle.dump(legacy_payload, fp)

    model = XGBoostMLModel()
    _force_fallback(model)
    model.load(path)

    # Unsafe legacy checkpoint should be dropped to neutral predictions.
    p = float(model.predict_proba(np.zeros((32,), dtype=np.float32)))
    assert abs(p - 0.5) < 1e-6
