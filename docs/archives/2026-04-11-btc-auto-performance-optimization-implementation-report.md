# BTC Auto Performance Optimization - Implementation Report

Date: 2026-04-11  
Scope: `src/btc_auto` (Wave 1 only)

## 1) What changed

- `src/btc_auto/ml/trainer.py`
  - Optimized sequence construction with stride-based sliding windows + safe fallback.
  - Replaced dict/loop remap in evaluation with vectorized index remap.
  - Reduced repeated conversion on evaluation hot path.
- `src/btc_auto/ml/feature_builder.py`
  - Vectorized time encoding (`hour_sin/cos`, `dow_sin/cos`) without per-row datetime loop for encoding.
  - Standardized internal numeric arrays to float32 where safe.
- `src/btc_auto/ml/ml_signal_engine.py`
  - Reduced temporary allocations in online update via single-pass packed arrays.
  - Kept order/label semantics unchanged.
- `src/btc_auto/ml/models/bayesian_model.py`
  - Optimized batch predict/update with batch bucket key precomputation and grouped probability lookup.
  - Preserved existing bucket boundaries/semantics.
- `src/btc_auto/ml/backtester.py`
  - Moved close extraction to direct ndarray path and reduced list conversion overhead.

## 2) Safety net added before optimization

- New tests:
  - `tests/btc_auto/ml/test_trainer.py`
    - sequence alignment and end-index contract
    - dtype boundaries (`float32/int8/int64`)
    - fallback remap behavior for missing sequence rows
- Expanded tests:
  - `tests/btc_auto/ml/test_bayesian_model.py`:
    - batch parity vs single-update semantics
    - batch dtype/output boundary
  - `tests/btc_auto/ml/test_feature_builder.py`:
    - dtype assertions (`float32` values/sequence, `int64` indices)
  - `tests/btc_auto/ml/test_ml_signal_engine.py`:
    - online update order/label preservation

## 3) Benchmark evidence (before/after)

Source:
- `reports/2026-04-11-btc-auto-perf-baseline.json`
- `reports/2026-04-11-btc-auto-perf-wave1-after.json`
- `reports/2026-04-11-btc-auto-perf-before-after-wave1.md`

Fixture:
- deterministic synthetic candles
- single-process, single-market
- `fixture_candles=2500`

Metrics:

| Metric | Baseline | After Wave1 | Delta |
|---|---:|---:|---:|
| train_runtime_ms | 18451.603700 | 7112.403700 | -61.46% |
| feature_build_runtime_ms | 17.230280 | 25.467000 | +47.80% |
| predict_latency_ms | 0.005793 | 0.005902 | +1.88% |
| online_update_latency_ms | 0.276040 | 0.304180 | +10.19% |
| peak_alloc_mb | 5.367343 | 5.239231 | -2.39% |
| rss_delta_mb | 16.000000 | 1.242188 | -92.24% |

## 4) Regression and parity evidence

Commands run:

```bash
pytest tests/btc_auto/ml -q
```

Result: `26 passed`

Parity contract used:
- labels/directions: exact match
- probabilities/scores: absolute tolerance `<= 1e-6`

## 5) Wave 2 / Wave 3 gate decision

- Gate status: **closed**
- Rationale:
  - Wave 1 already delivered major train runtime improvement and memory improvement.
  - Additional optimizations (Wave 2/3) increase complexity/risk and require production-like hotspot confirmation first.

## 6) Benchmark runbook (for future drift checks)

Run baseline/after on current branch:

```bash
PYTHONPATH=. python scripts/btc_auto_perf_benchmark.py --label baseline --candles 2500 --json-out reports/2026-04-11-btc-auto-perf-baseline.json --md-out reports/2026-04-11-btc-auto-perf-baseline.md
PYTHONPATH=. python scripts/btc_auto_perf_benchmark.py --label wave1-after --candles 2500 --json-out reports/2026-04-11-btc-auto-perf-wave1-after.json --md-out reports/2026-04-11-btc-auto-perf-wave1-after.md
```

Then compare using:
- `reports/2026-04-11-btc-auto-perf-before-after-wave1.md`

## 7) Deferred items

- Re-open Wave 2 only if production-like profile confirms persistent bottleneck.
- Executor test contract was aligned with current `BTCExecutor` requirement (`order_builder`) and full `tests/btc_auto` is now green.
