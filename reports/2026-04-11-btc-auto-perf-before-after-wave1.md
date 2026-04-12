# BTC Auto Performance Before/After (Wave 1)

- baseline: `2026-04-11-btc-auto-perf-baseline.json`
- after: `2026-04-11-btc-auto-perf-wave1-after.json`
- fixture_candles: `2500`

| Metric | Baseline | After Wave1 | Delta |
|---|---:|---:|---:|
| train_runtime_ms | 18451.603700 | 7112.403700 | -61.45% |
| feature_build_runtime_ms | 17.230280 | 25.467000 | +47.80% |
| predict_latency_ms | 0.005793 | 0.005902 | +1.88% |
| online_update_latency_ms | 0.276040 | 0.304180 | +10.19% |
| peak_alloc_mb | 5.367343 | 5.239231 | -2.39% |
| rss_delta_mb | 16.000000 | 1.242188 | -92.24% |

## Gate decision

- Wave 2/3 gate remains CLOSED for now because core train runtime gain is already substantial and no new verified high-impact hotspot justifies added risk.
- If needed, rerun under production-like workload/threading and open Wave 2 only when a persistent bottleneck is confirmed.

## Parity contract

- labels/directions: exact match
- probabilities/scores: abs tolerance <= 1e-6
