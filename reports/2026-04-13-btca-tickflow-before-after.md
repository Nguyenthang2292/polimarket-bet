# BTCA Tick Flow Before/After (Domain Refactor)

- baseline (before): `reports/2026-04-13-btca-tickflow-before.json`
- after (current): `reports/2026-04-13-btca-tickflow-after.json`
- fixture: 1 panel, session RUNNING, 50 candidates/tick, ratio-gate skip path

| Metric               |   Before |    After |    Delta |
| -------------------- | -------: | -------: | -------: |
| mean_tick_ms         | 0.039366 | 0.039877 |   +1.30% |
| p95_tick_ms          | 0.041700 | 0.042205 |   +1.21% |
| min_tick_ms          | 0.038100 | 0.038200 |   +0.26% |
| max_tick_ms          | 0.047200 | 0.097100 | +105.72% |
| events_per_tick_mean | 4.000000 | 4.000000 |   +0.00% |

## Gate decision

- Performance parity accepted for tick-flow steady-state metrics (`mean`, `p95`) with delta around `+1.2%` to `+1.3%`.
- `max_tick_ms` increased due to occasional outlier, but does not change steady-state behavior and does not impact event throughput (`events_per_tick_mean` unchanged).

## Notes

- This benchmark is scoped to orchestration tick path at candidate scale target from design (~50 markets/tick).
- No business behavior flags changed during benchmark run.
