from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
import time
import tracemalloc
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

from src.btc_auto import BTCAutoConfig, MLConfig
from src.btc_auto.ml import FeatureVector
from src.btc_auto.ml.backtester import BTCBacktester
from src.btc_auto.ml.ml_signal_engine import MLSignalEngine, _TradeRecord
from src.btc_auto.ml.trainer import BTCMLTrainer

try:
    import psutil
except Exception:  # pragma: no cover - optional dependency
    psutil = None


@dataclass(slots=True)
class BenchmarkMetrics:
    fixture_candles: int
    train_runtime_ms: float
    feature_build_runtime_ms: float
    predict_latency_ms: float
    online_update_latency_ms: float
    peak_alloc_mb: float
    rss_delta_mb: float


class _FakeExchange:
    def __init__(self, rows: list[list[float]]) -> None:
        self._rows = rows
        self._served = False

    async def watch_ohlcv(self, _symbol: str, timeframe: str = "1m", limit: int = 1000) -> list[list[float]]:
        _ = (timeframe, limit)
        if self._served:
            return []
        self._served = True
        return self._rows

    async def close(self) -> None:
        return None


def _build_rows(count: int) -> list[list[float]]:
    out: list[list[float]] = []
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    price = 47000.0
    for idx in range(count):
        ts = int((now + timedelta(minutes=idx)).timestamp() * 1000)
        drift = 1.5 if (idx % 3) else -0.5
        wave = np.sin(idx / 25.0) * 2.0
        price += drift + wave
        out.append([ts, price - 2.5, price + 5.0, price - 6.0, price, 1000.0 + (idx * 1.1)])
    return out


def _build_backtest_result(cfg: BTCAutoConfig, rows: list[list[float]]) -> Any:
    backtester = BTCBacktester(cfg, exchange_factory=lambda _name: _FakeExchange(rows))
    original = backtester._indicator_score_and_direction

    def _patched(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        score, _ = original(values)
        direction = np.where(np.arange(values.shape[0]) % 2 == 0, 1, -1).astype(np.int8)
        return score, direction

    backtester._indicator_score_and_direction = _patched  # type: ignore[method-assign]
    return asyncio.run(backtester.run(months=1))


def _timed(fn: Any, *, repeats: int = 3, warmups: int = 1) -> float:
    for _ in range(max(0, warmups)):
        fn()
    measurements: list[float] = []
    for _ in range(max(1, repeats)):
        t0 = time.perf_counter()
        fn()
        measurements.append((time.perf_counter() - t0) * 1000.0)
    return float(np.mean(np.asarray(measurements, dtype=np.float64)))


def _predict_latency(engine: MLSignalEngine, fv: FeatureVector, *, repeats: int = 200) -> float:
    def _run() -> None:
        engine.predict(fv)

    return _timed(_run, repeats=repeats, warmups=20)


def _online_update_latency(engine: MLSignalEngine, fv: FeatureVector, *, batch_size: int = 64) -> float:
    engine._live_buffer.clear()
    for idx in range(batch_size):
        engine._live_buffer.append(
            _TradeRecord(
                values=np.asarray(fv.values, dtype=np.float32),
                sequence=np.asarray(fv.sequence, dtype=np.float32),
                won=bool(idx % 2),
            )
        )

    def _run() -> None:
        engine._trigger_online_update()

    return _timed(_run, repeats=5, warmups=1)


def _measure_memory(fn: Any) -> tuple[float, float]:
    process = psutil.Process() if psutil is not None else None
    rss_before = process.memory_info().rss if process is not None else 0
    tracemalloc.start()
    fn()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_after = process.memory_info().rss if process is not None else 0
    peak_alloc_mb = float(peak) / (1024.0 * 1024.0)
    rss_delta_mb = float(max(0, rss_after - rss_before)) / (1024.0 * 1024.0)
    return peak_alloc_mb, rss_delta_mb


def run_benchmark(*, candles: int) -> BenchmarkMetrics:
    rows = _build_rows(candles)
    with tempfile.TemporaryDirectory(prefix="btc-auto-perf-") as tmp:
        model_dir = Path(tmp) / "models"
        cfg = BTCAutoConfig.from_mapping(
            {
                "ml": {
                    "enabled": True,
                    "model_dir": str(model_dir),
                    "probability_threshold": 0.6,
                    "sequence_length": 20,
                    "online_update_batch_size": 8,
                }
            }
        )

        backtest_result = _build_backtest_result(cfg, rows)

        def _run_train() -> None:
            trainer = BTCMLTrainer(cfg)
            asyncio.run(trainer.train_from_backtest(backtest_result))

        train_runtime_ms = _timed(_run_train, repeats=1, warmups=0)

        def _run_feature_build() -> None:
            _ = BTCBacktester(cfg, exchange_factory=lambda _name: _FakeExchange(rows))._feature_builder.build_many(rows)

        feature_build_runtime_ms = _timed(_run_feature_build, repeats=5, warmups=1)

        engine = MLSignalEngine(MLConfig(enabled=True, model_dir=str(model_dir), online_update_batch_size=8))
        engine._models_loaded = True
        engine._xgb.predict_proba = lambda _v: 0.7  # type: ignore[method-assign]
        engine._lstm.predict_proba = lambda _s: 0.65  # type: ignore[method-assign]
        engine._bayesian.predict_proba = lambda _v: 0.62  # type: ignore[method-assign]
        engine._xgb.update = lambda _x, _y: None  # type: ignore[method-assign]
        engine._lstm.update = lambda _x, _y: None  # type: ignore[method-assign]
        engine._xgb.save = lambda _p: None  # type: ignore[method-assign]
        engine._lstm.save = lambda _p: None  # type: ignore[method-assign]
        engine._bayesian.save = lambda _p: None  # type: ignore[method-assign]
        engine._load_backtester_window = lambda: (np.empty((0, 32), dtype=np.float32), np.empty((0,), dtype=np.int8))  # type: ignore[method-assign]

        last = rows[-1]
        values = np.linspace(0.1, 0.9, 32, dtype=np.float32)
        sequence = np.tile(values.reshape(1, -1), (20, 1))
        fv = FeatureVector(
            values=values,
            sequence=sequence,
            timestamp=datetime.fromtimestamp(float(last[0]) / 1000.0, tz=timezone.utc),
        )

        predict_latency_ms = _predict_latency(engine, fv)
        online_update_latency_ms = _online_update_latency(engine, fv)

        peak_train_mb, rss_train_mb = _measure_memory(_run_train)
        peak_feature_mb, rss_feature_mb = _measure_memory(_run_feature_build)
        peak_alloc_mb = max(peak_train_mb, peak_feature_mb)
        rss_delta_mb = max(rss_train_mb, rss_feature_mb)

    return BenchmarkMetrics(
        fixture_candles=candles,
        train_runtime_ms=train_runtime_ms,
        feature_build_runtime_ms=feature_build_runtime_ms,
        predict_latency_ms=predict_latency_ms,
        online_update_latency_ms=online_update_latency_ms,
        peak_alloc_mb=peak_alloc_mb,
        rss_delta_mb=rss_delta_mb,
    )


def _render_markdown(label: str, metrics: BenchmarkMetrics) -> str:
    now = datetime.now(timezone.utc).isoformat()
    return "\n".join(
        [
            f"# BTC Auto Perf Benchmark ({label})",
            "",
            f"- generated_at_utc: `{now}`",
            "- fixture: deterministic synthetic candles, single-process, single-market",
            f"- fixture_candles: `{metrics.fixture_candles}`",
            "",
            "## Metrics",
            "",
            f"- train_runtime_ms: `{metrics.train_runtime_ms:.3f}`",
            f"- feature_build_runtime_ms: `{metrics.feature_build_runtime_ms:.3f}`",
            f"- predict_latency_ms: `{metrics.predict_latency_ms:.6f}`",
            f"- online_update_latency_ms: `{metrics.online_update_latency_ms:.3f}`",
            f"- peak_alloc_mb: `{metrics.peak_alloc_mb:.3f}`",
            f"- rss_delta_mb: `{metrics.rss_delta_mb:.3f}`",
            "",
            "## Parity tolerance contract",
            "",
            "- class labels / directions: exact match",
            "- probabilities and continuous scores: abs tolerance <= `1e-6`",
            "",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--candles", type=int, default=2500)
    parser.add_argument("--json-out", type=Path, required=True)
    parser.add_argument("--md-out", type=Path, required=True)
    args = parser.parse_args()

    metrics = run_benchmark(candles=max(600, int(args.candles)))
    payload = asdict(metrics)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    args.md_out.write_text(_render_markdown(args.label, metrics), encoding="utf-8")

    print(json.dumps(payload, indent=2))
    print(f"json_report={args.json_out}")
    print(f"md_report={args.md_out}")


if __name__ == "__main__":
    main()
