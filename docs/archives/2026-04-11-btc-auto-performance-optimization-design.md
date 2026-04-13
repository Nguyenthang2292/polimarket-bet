# BTC Auto Performance Optimization Design

Date: 2026-04-11
Status: Finalized design (no code changes)
Scope: src/btc_auto only
Priority rule: impact > safety > effort

## 1) Understanding summary

- Goal: Rasoat toan bo src/btc_auto va chi ra diem co the toi uu toc do.
- This is a design/review phase only; no behavior change and no implementation in this phase.
- Targets include: live runtime latency, train/update time, backtester + feature generation speed, CPU/RAM, and model/data IO path.
- Scale assumption: single process, single market/session live.
- Reliability requirement: keep business behavior unchanged; optimize internals only.
- Security/privacy requirement: do not add sensitive logging; do not change data persistence flow.
- Maintainability: can accept new dependency only if speedup is clearly justified.

## 2) Assumptions

- Baseline behavior and outputs must remain equivalent (same decisions/signals within numeric tolerance where relevant).
- Existing persistence paths and artifact names remain unchanged.
- Profiling and benchmark runs are available before/after each wave.
- Float32 can be used more consistently in hot numeric paths without breaking model semantics.

## 3) Explicit non-goals

- No architecture rewrite.
- No model strategy changes (thresholds/weights/labels remain as-is).
- No change to external exchange/network behavior.
- No immediate move to Cython/Rust unless Wave 1 and Wave 2 still leave major bottlenecks.

## 4) Final design approach

Recommended approach: Vectorization-first + memory-path cleanup (safe-first), then measure, then escalate only if needed.

Alternative 2: Numba JIT for selected kernels (only if profile proves remaining Python-loop bottleneck).
Alternative 3: Native SIMD path (Cython/Rust) for very hot kernels only after strong evidence.

## 5) Ranked hotspot map (impact > safety > effort)

Top hotspots in src/btc_auto:

1. trainer._build_sequences loop copy
   - File: src/btc_auto/ml/trainer.py
   - Why: O(n * seq_len * features) loop with per-window copy.
   - Direction: sliding-window view / stride-based approach with strict safety checks.

2. feature_builder time encoding loop + float64-heavy path
   - File: src/btc_auto/ml/feature_builder.py
   - Why: per-row datetime loop + trig in Python; memory bandwidth overhead from float64.
   - Direction: vectorized time encoding + normalize dtype flow to float32 where safe.

3. ml_signal_engine live buffer conversion in online update
   - File: src/btc_auto/ml/ml_signal_engine.py
   - Why: multiple list comprehensions and repeated array creation in hot update path.
   - Direction: single-pass construction and reduced temporary allocations.

4. bayesian_model batch predict/update per-row loops
   - File: src/btc_auto/ml/models/bayesian_model.py
   - Why: row-wise Python dispatch, repeated bucketing and dict lookup.
   - Direction: batch bucketing/grouped update while preserving bucket semantics.

5. trainer.evaluate mapping for seq probs
   - File: src/btc_auto/ml/trainer.py
   - Why: dict + loop remap overhead.
   - Direction: vectorized index remap.

6. repeated defensive np.asarray/astype wraps on hot paths
   - Files: src/btc_auto/ml/trainer.py, src/btc_auto/ml/ml_signal_engine.py
   - Why: avoidable conversions and copies.
   - Direction: convert once at boundary, keep dtype stable through pipeline.

7. backtester close extraction/list conversion
   - File: src/btc_auto/ml/backtester.py
   - Why: Python list extraction where vectorized slice/indexing can be used.
   - Direction: direct array path.

8. signal_engine legacy loop-based indicator helpers
   - File: src/btc_auto/signal_engine.py
   - Why: loop math in utility functions.
   - Direction: optimize only after ML pipeline hotspots, because lower impact at single-market scale.

## 6) Wave plan

### Wave 1 (high impact, low-to-medium risk)

- Vectorize sequence build and sequence probability alignment.
- Vectorize time encoding in feature builder.
- Reduce live buffer allocation overhead in ML online update.
- Remove redundant array conversions in trainer/evaluate/inference boundary.

Expected outcome:
- Significant reduction in train/backtest CPU time.
- Noticeable reduction of live update latency and memory churn.

### Wave 2 (after measuring Wave 1)

- Deep memory-layout tuning (copy elimination, contiguous constraints, preallocation refinements).
- Optional grouped Bayesian path refinement if still hot.

### Wave 3 (only if justified by profile)

- Numba/Cython/native SIMD for remaining proven hotspots.

## 7) Measurement and verification design

Required baseline metrics before any code change:

- End-to-end train runtime (trainer).
- Feature batch build runtime (feature_builder).
- Predict and online-update latency (ml_signal_engine).
- Peak RSS / allocation pressure around hot paths.

Correctness checks (must-pass):

- No regression in decision direction behavior for fixed datasets.
- Model metric drift only within predefined tolerance.
- Existing tests under tests/btc_auto and tests/btc_auto/ml remain green.

## 8) Risk matrix

- Sequence alignment risk (high impact, medium risk)
  - Mitigation: targeted regression tests for index/end alignment.
- Bayesian bucket semantic drift (medium impact, medium risk)
  - Mitigation: bucket-level invariants and before/after parity tests.
- Hidden dtype drift (medium impact, low risk)
  - Mitigation: strict dtype assertions on critical boundaries.
- Microbenchmark trap under threads (measurement risk)
  - Mitigation: benchmark in realistic threaded runtime, not only isolated unit loops.

## 9) Decision log

- D1: Scope fixed to src/btc_auto.
- D2: Priority rule fixed to impact > safety > effort.
- D3: Reliability-first optimization policy (no business logic change).
- D4: Wave-based rollout to control risk and isolate gains.
- D5: Baseline-first, optimize-second, benchmark each wave.
- D6: Escalate to JIT/native only with evidence after Wave 1/2.
- D7: Independent peer review performed before finalizing design; hotspot ranking refined.

## 10) Final accepted design

- Start with Wave 1 vectorization + conversion/memory cleanup.
- Keep external behavior unchanged.
- Validate with metric gates and regression tests.
- Re-profile and only then decide whether Wave 2 or Wave 3 is needed.

## 11) Implementation update (2026-04-11)

- Wave 1 implemented across:
  - `src/btc_auto/ml/trainer.py`
  - `src/btc_auto/ml/feature_builder.py`
  - `src/btc_auto/ml/ml_signal_engine.py`
  - `src/btc_auto/ml/models/bayesian_model.py`
  - `src/btc_auto/ml/backtester.py`
- Safety-net tests expanded before optimization (`tests/btc_auto/ml/*`).
- Benchmark reports generated:
  - `reports/2026-04-11-btc-auto-perf-baseline.{json,md}`
  - `reports/2026-04-11-btc-auto-perf-wave1-after.{json,md}`
  - `reports/2026-04-11-btc-auto-perf-before-after-wave1.md`
- Gate decision: keep Wave 2/3 closed until a production-like profile confirms persistent bottleneck.

---

Ready for implementation planning when requested.
