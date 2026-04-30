---
name: pinescript-python-parity
description: Validate behavioral parity between PineScript and Python implementations for indicators and strategies. Use when checking PineScript migration correctness, bar-by-bar equivalence, signal parity, or backtest parity.
risk: medium
source: project
---

# PineScript Python Parity

Use this skill when the goal is to verify whether code converted from PineScript to Python is behaviorally correct.

## Constraints

- Do not provide a generic code review that ignores trading-engine semantics.
- Do not claim parity unless outputs, assumptions, and data alignment are explicitly verified.
- Do not modify production logic before defining parity criteria and source of truth.
- Focus on behavioral parity only.

## What To Check

- Data parity: symbol, timeframe, timezone, session filters, warmup bars, adjusted/raw OHLCV.
- Series parity: indicator values per bar, including NaN/na handling and initialization behavior.
- Signal parity: long/short, entry/exit, alert, and state transition bars.
- Strategy parity: commission, slippage, pyramiding, sizing, order timing, fill assumptions, lookahead behavior.
- Engine semantics: `request.security`, `barstate`, repaint risk, indexing offsets, crossover semantics.

## Workflow

1. Identify source of truth.
   Resolve PineScript source file, Python target file, dataset, and reference outputs.
2. Define parity contract.
   Declare exact outputs to compare (series, signals, trades, performance metrics) and tolerances.
3. Build verification harness.
   Add/refine tests, fixtures, and comparison scripts on identical input data.
4. Execute comparison.
   Compare bar-by-bar outputs first, then signal timing, then backtest outcomes.
5. Isolate mismatches.
   Classify root cause: indexing, warmup, na propagation, fill model, session logic, timeframe aggregation, logic bug.
6. Propose minimal corrective action.
   Recommend smallest code/test change needed to restore parity.

## Output Format

Return results in this structure:

### Scope

- PineScript source
- Python target
- Dataset and timeframe
- Compared outputs

### Verification Status

- Passed checks
- Failed checks
- Checks not run

### Findings

- For each mismatch: location, symptom, likely cause, confidence, proposed fix

### Next Actions

- Exact tests/scripts to add or run next

## Working Rules

- Prefer deterministic fixtures over ad hoc inspection.
- Prefer bar-by-bar comparisons before aggregate-performance comparisons.
- When TradingView exports are unavailable, declare approximation limits and lower confidence.
- If exact TradingView parity is required, be strict with startup bars, na behavior, and order timing.

## Trigger Examples

- "so sánh code chuyển từ PineScript sang Python"
- "kiểm tra parity PineScript và Python"
- "bar-by-bar mismatch giữa TradingView và Python"
- "xác minh migration PineScript strategy sang Python"
