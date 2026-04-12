# TP Realtime M5 Assurance Benchmark Report

Generated at: 2026-04-12T07:53:49.178456+00:00

## Scenarios

- 1 token trigger continuous
- 3 token trigger simultaneous
- 5 token trigger simultaneous

## KPI Summary

| Scenario | Ack P50 (ms) | Ack P95 (ms) | Ack P99 (ms) | Fill P50 (ms) | Fill P95 (ms) | Fill P99 (ms) | QueueAge P50 (s) | QueueAge P95 (s) | QueueAge P99 (s) | Stale Ratio | Starvation |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| 1 token | 0.65 | 0.65 | 0.65 | 0.65 | 0.65 | 0.65 | 0.00 | 0.00 | 0.00 | 0.000 | YES |
| 3 token | 1.82 | 2.12 | 2.15 | 1.82 | 2.12 | 2.15 | 0.00 | 0.00 | 0.00 | 0.333 | YES |
| 5 token | 2.04 | 2.70 | 2.77 | 2.04 | 2.70 | 2.77 | 0.00 | 0.00 | 0.00 | 0.200 | YES |

## Release Gate (5-token)

- P95 SLA B <= 1s (detect->ack): PASS
- P95 SLA C <= 3s (detect->fill): PASS
- No starvation in 5-token run: PASS

## Verdict: GO

## Notes

- This benchmark is synthetic and deterministic in local test conditions.
- Use production-shadow data for final release approval if required by ops policy.
