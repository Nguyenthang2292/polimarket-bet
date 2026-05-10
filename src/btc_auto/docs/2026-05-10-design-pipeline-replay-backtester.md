# Design: Pipeline Replay Backtester for `btc_auto`

**Date:** 2026-05-10  
**Status:** Draft design, user-approved direction  
**Scope:** Build an execution-realistic Polymarket backtester for `src/btc_auto` that replays the current BTC auto pipeline using historical/API market snapshots plus BTC OHLCV data.

---

## 1. Understanding Summary

- Build a new backtester for `src/btc_auto`, separate from the existing ML dataset backtester in `src/btc_auto/ml/backtester.py`.
- Use Polymarket historical/API snapshots plus BTC OHLCV as the phase-one source of truth.
- Replay the existing `btc_auto` pipeline as closely as possible: candidate selection, gates, sizing, entry price, fees, simulated execution, and settlement.
- Use a pragmatic fill model: prefer ask/orderbook data; fall back to mid/last price plus slippage buffer when ask data is missing.
- Target 7-14 days of 5-minute BTC up/down data for phase one.
- Support a quick manual infrastructure test in about 20 minutes.
- Support multivariate sweeps, 3-fold cross-validation, and overfitting checks in about 2 hours on cached data.
- Dry-run live mode is read-only plus simulated submit. It may read real market/orderbook/balance data but must not call live order-submit endpoints.
- Treat NSF/insufficient-funds events as first-class execution outcomes and include them in backtest/live parity reports.
- Deploy only when backtest ROI/EV per trade matches dry-run/live simulated ROI within about 3 percentage points.

---

## 2. Current State

Existing relevant code:

| Area | Current capability | Gap for this design |
| --- | --- | --- |
| `src/btc_auto/ml/backtester.py` | Fetches BTC OHLCV, builds features, labels directional win/loss | Does not model Polymarket entry price, fills, fees, NSF, settlement, or time cohorts |
| `CandidateSelector` | Runs real selection flow, primary probability, market signal layer, EV/Bayesian/Brownian gates | Uses live-oriented dependencies and current time assumptions |
| `BTCExecutor` | Handles live/paper order placement, skip info, sizing, fee-aware metadata | Needs a replay-side execution simulator rather than live order submission |
| `src/paper_trading` | Basic session, replay, and martingale analysis | Not tailored to BTC 5m windows, Polymarket snapshots, sweep/CV, or live parity |
| `BTCAutoConfig` | Already contains strategy/gate/sizing configs | Needs backtesting-specific run config and sweep parameter overlay |

The new backtester should reuse the existing pipeline logic where practical, but it must isolate live I/O behind offline adapters.

---

## 3. Non-Goals

- Do not replace `src/btc_auto/ml/backtester.py`.
- Do not create a generic strategy framework in phase one.
- Do not submit real CLOB orders during dry-run.
- Do not require private keys for offline backtesting.
- Do not require DynamoDB for phase-one datasets.
- Do not assume win rate alone proves profitability.
- Do not silently drop NSF, no-fill, unresolved, or data-quality failures from reports.

---

## 4. Decision Log

| ID | Decision | Alternatives considered | Rationale |
| --- | --- | --- | --- |
| D1 | Use historical/API Polymarket snapshots plus BTC OHLCV | Live event log, hybrid-first | User selected source B |
| D2 | Use pragmatic fill simulation | Strict ask-only, forward-only collector | User selected pragmatic fill to keep enough samples |
| D3 | Replay the existing `btc_auto` pipeline | New strategy template, both equally | User selected current pipeline replay |
| D4 | Start with 7-14 days of data | 30-90 days, 6-12 months | Faster phase-one validation and 2-hour sweep target |
| D5 | Dry-run is read-only plus simulated submit | Real zero-balance submit, flag-gated submit | User selected no real order submission |
| D6 | ROI/EV per trade is the deploy gate | Win rate, multi-metric gate | User selected ROI/EV as primary gate |
| D7 | Store phase-one datasets locally | DynamoDB, hybrid | User selected local files |
| D8 | Use Pipeline Replay Backtester architecture | Dataset-first, paper-trading extension | Best fit for live parity |
| D9 | Create a new `src/btc_auto/backtesting` package | Extend ML backtester | Avoid mixing ML labeling with execution replay |
| D10 | Inject offline adapters into replay | Let live components fetch directly | Prevent accidental network calls and make runs reproducible |
| D11 | Store event-level records as source of truth | Aggregate-only reports | Required for NSF, skip, cohort, and parity analysis |
| D12 | Model NSF as execution status | Exception or omitted trade | NSF is a real signal and must affect parity |
| D13 | Materialize cohort labels per decision | Compute cohorts only in reports | Faster sweeps and stable report semantics |

---

## 5. Proposed Package

Add a new package:

```text
src/btc_auto/backtesting/
  __init__.py
  config.py
  data_cache.py
  replay_clock.py
  market_timeline.py
  adapters.py
  pipeline_adapter.py
  execution_simulator.py
  settlement_resolver.py
  metrics.py
  sweeps.py
  validation.py
  reports.py
```

Optional CLI entry point:

```text
scripts/btc_auto_backtest.py
```

Suggested local runtime output:

```text
runtime/btc_auto/backtesting/
  cache/
    btc_ohlcv/
    polymarket_snapshots/
    resolved_markets/
  runs/
    <run_id>/
      config.json
      decisions.parquet
      executions.parquet
      metrics.json
      report.md
```

---

## 6. Architecture

Primary flow:

```text
BacktestRunConfig
  -> HistoricalDataCache.load_or_fetch()
  -> ReplayClock emits window_open and window_open_plus_60s timestamps
  -> MarketTimeline builds snapshots for each timestamp
  -> PipelineReplayAdapter runs CandidateSelector with offline dependencies
  -> ExecutionSimulator applies fill, slippage, fee, and NSF rules
  -> SettlementResolver labels win/loss/unresolved
  -> MetricsEngine computes ROI, EV, WR, cohorts, parity
  -> ReportWriter writes Markdown/JSON/Parquet outputs
```

The key rule is that the replay adapter owns all substitutions for live dependencies:

- Signal engine reads BTC OHLCV from cache.
- Market finder reads historical Polymarket snapshot timeline.
- CLOB price resolver reads cached orderbook/snapshot data.
- Wallet/balance resolver reads simulated balance snapshots.
- Clock reads replay timestamp, not wall-clock time.
- Executor is replaced by `ExecutionSimulator`.

---

## 7. Backtest Run Config

`BacktestRunConfig` should be a pure dataclass that can round-trip to JSON.

```python
@dataclass(slots=True)
class BacktestRunConfig:
    run_id: str
    start_at: datetime
    end_at: datetime
    symbol: str = "BTC/USDT"
    polymarket_slug_prefix: str = "btc-updown-5m"
    checkpoints: tuple[str, ...] = ("open", "plus_60s")
    initial_cash_usdc: float = 100.0
    fixed_order_amount_usdc: float = 1.0
    fee_rate_default: float = 0.02
    slippage_buffer: float = 0.01
    fallback_price_mode: Literal["ask", "mid_slippage", "last_slippage"] = "mid_slippage"
    unresolved_policy: Literal["exclude", "mark_unresolved"] = "mark_unresolved"
    local_cache_dir: str = "runtime/btc_auto/backtesting/cache"
    output_dir: str = "runtime/btc_auto/backtesting/runs"
```

Parameter sweeps should be expressed as overlays on top of a base `BTCAutoConfig` plus a `BacktestRunConfig`.

---

## 8. Data Cache

`HistoricalDataCache` responsibilities:

- Fetch or load BTC OHLCV for the configured period.
- Fetch or load Polymarket BTC 5-minute market metadata.
- Fetch or load price snapshots/orderbook snapshots where available.
- Fetch or load market resolution metadata.
- Persist cache locally as Parquet when pandas/pyarrow are available, otherwise JSONL.
- Attach data-quality flags to every snapshot.

Minimum cache records:

```python
@dataclass(slots=True)
class CachedBTCBar:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

@dataclass(slots=True)
class CachedMarketSnapshot:
    market_id: str
    condition_id: str
    slug: str
    window_open_ts: int
    observed_at: datetime
    closes_at: datetime
    yes_token: str | None
    no_token: str | None
    yes_price: float | None
    no_price: float | None
    best_ask_yes: float | None
    best_ask_no: float | None
    best_bid_yes: float | None
    best_bid_no: float | None
    last_price_yes: float | None
    last_price_no: float | None
    liquidity: float | None
    data_quality_flags: tuple[str, ...]

@dataclass(slots=True)
class CachedResolution:
    market_id: str
    condition_id: str
    resolved_at: datetime | None
    winner: Literal["YES", "NO"] | None
    source: str
```

Data quality flags should include:

- `missing_orderbook`
- `missing_best_ask`
- `missing_best_bid`
- `fallback_mid_used`
- `fallback_last_used`
- `stale_snapshot`
- `unresolved_market`
- `invalid_price`

---

## 9. Replay Clock

Every BTC 5-minute market must be evaluated at two mandatory checkpoints:

| Checkpoint | Timestamp |
| --- | --- |
| `open` | `window_open_ts` |
| `plus_60s` | `window_open_ts + 60 seconds` |

This directly covers the rule:

> Always test entries at window open and 60 seconds in.

`ReplayClock` should expose:

```python
class ReplayClock:
    def iter_checkpoints(self) -> Iterator[ReplayCheckpoint]: ...

@dataclass(slots=True)
class ReplayCheckpoint:
    market_id: str
    checkpoint: Literal["open", "plus_60s"]
    observed_at: datetime
    window_open_ts: int
```

The replay clock must be deterministic and independent of wall-clock time.

---

## 10. Pipeline Replay Adapter

`PipelineReplayAdapter` runs the existing selection logic while substituting offline dependencies.

Responsibilities:

- Build a `Market` object from `CachedMarketSnapshot`.
- Provide an offline signal engine with `get_signal()` and `latest_candles()`.
- Patch or inject time-sensitive dependencies so they use `ReplayCheckpoint.observed_at`.
- Call `CandidateSelector.select_best_opportunity([market])`.
- Convert the returned opportunity into a `ReplayDecision`.
- Record both selected and skipped cases.

Minimum decision record:

```python
@dataclass(slots=True)
class ReplayDecision:
    decision_id: str
    run_id: str
    fold_id: str | None
    params_hash: str
    market_id: str
    condition_id: str
    checkpoint: Literal["open", "plus_60s"]
    observed_at: datetime
    outcome: Literal["YES", "NO"] | None
    direction: Literal["UP", "DOWN", "NEUTRAL"] | None
    signal_score: int | None
    probability: float | None
    entry_price_raw: float | None
    entry_price_effective: float | None
    strategy: str | None
    skip_reason: str | None
    metadata: dict[str, Any]
```

Skip records are required. A checkpoint with no trade is still a useful observation.

---

## 11. Entry Price and Fill Model

Price resolution order:

1. Use side-specific best ask when available.
2. Use side-specific snapshot price when best ask is unavailable.
3. Use side-specific mid price when bid/ask exist but ask is missing.
4. Use side-specific last price when mid is unavailable.
5. Mark as skipped when no valid price can be resolved.

Pragmatic fallback formula:

```text
effective_price = fallback_price + slippage_buffer
effective_price = clamp(effective_price, 0.01, 0.99)
```

For NO side:

```text
no_snapshot_price = no_price if present else 1.0 - yes_price
```

Fill status:

| Status | Meaning |
| --- | --- |
| `filled` | Simulated order had valid price and enough cash |
| `skipped` | No executable decision or invalid data |
| `nsf` | Signal wanted entry but simulated cash/allowance was insufficient |
| `unresolved` | Filled but no settlement label is available |

Execution record:

```python
@dataclass(slots=True)
class SimulatedExecution:
    execution_id: str
    decision_id: str
    status: Literal["filled", "skipped", "nsf", "unresolved"]
    fill_model: Literal["ask", "snapshot", "mid_slippage", "last_slippage", "none"]
    amount_usdc: float
    shares: float
    entry_price: float | None
    fee_usdc: float
    cash_before: float
    cash_after: float
    winner: Literal["YES", "NO"] | None
    pnl_usdc: float | None
    roi: float | None
    metadata: dict[str, Any]
```

---

## 12. NSF Modeling

NSF must be treated as a real signal.

Simulation rule:

```text
required_cash = amount_usdc + fee_buffer
if simulated_cash < required_cash:
    status = "nsf"
```

The NSF event must preserve:

- intended side
- intended entry price
- intended stake
- cash before attempt
- required cash
- missing cash amount
- market/checkpoint/cohort labels
- strategy and gate metadata

Backtest metrics must include two views:

1. **Intent metrics:** includes filled + NSF as attempted trades.
2. **Filled-only metrics:** includes only filled trades.

The deploy gate should use the same inclusion policy as live dry-run. Recommended default: ROI parity is computed on filled-only ROI, while NSF rate parity is reported separately and must not materially diverge.

---

## 13. Settlement and PnL

Settlement formula for binary Polymarket positions:

```text
shares = amount_usdc / entry_price
gross_proceeds = shares * 1.0 if outcome == winner else 0.0
pnl_usdc = gross_proceeds - amount_usdc - fee_usdc
roi = pnl_usdc / amount_usdc
```

Break-even rule:

```text
required_win_rate = entry_price + fee_rate_adjustment
```

Reports must highlight that a high win rate can still lose money when average entry is too high.

Required output metrics:

- total attempted trades
- filled trades
- NSF trades
- unresolved trades
- win rate
- average entry price
- average required break-even win rate
- average edge over break-even
- total PnL
- ROI per trade
- ROI by entry price bucket
- ROI by checkpoint
- ROI by time cohort

---

## 14. Entry Price Buckets

Materialize entry price buckets on each decision/execution:

| Bucket | Range |
| --- | --- |
| `lt_35c` | `< 0.35` |
| `35c_45c` | `0.35 <= price < 0.45` |
| `45c_55c` | `0.45 <= price < 0.55` |
| `55c_65c` | `0.55 <= price < 0.65` |
| `gte_65c` | `>= 0.65` |

Report must include:

- win rate by bucket
- ROI by bucket
- average entry by bucket
- trade count by bucket
- expected break-even delta by bucket

This prevents false confidence from win-rate-only strategies.

---

## 15. Time Cohorts

Factor in time-of-day effects:

| Cohort | Rule |
| --- | --- |
| `ASIA` | Configurable Asia session hours, default based on Asia/Bangkok local time |
| `US` | Configurable US market-active hours, evaluated in UTC or America/New_York |
| `EU_OVERLAP` | Optional overlap block |
| `OTHER` | Everything else |
| `weekday` | Monday-Friday |
| `weekend` | Saturday-Sunday |
| `work_hour` | Configurable local work-hour block |
| `off_hour` | Outside local work-hour block |

Default local timezone is `Asia/Bangkok`, matching the current environment.

Every decision/execution should include:

```python
time_region: str
weekday_type: Literal["weekday", "weekend"]
work_hour_flag: Literal["work_hour", "off_hour"]
utc_hour: int
local_hour: int
```

---

## 16. Sweeps

`SweepRunner` should support multivariate parameter grids.

Initial sweep dimensions:

- `score_threshold`
- `primary_probability.min_edge_pp`
- `primary_probability.min_margin_pp`
- `primary_probability.min_ev_threshold`
- `ev_gate.min_ev_threshold`
- `brownian_gate.min_bm_probability`
- `market_signal_layer.min_fusion_score`
- `market_signal_layer.min_fusion_confidence`
- `entry.poly_ratio_min`
- `entry.poly_ratio_max`
- `slippage_buffer`
- `fee_rate_default`
- entry checkpoint policy: `open`, `plus_60s`, `both`

Sweep output should include one row per parameter set:

```python
@dataclass(slots=True)
class SweepResult:
    params_hash: str
    params: dict[str, Any]
    total_trades: int
    filled_trades: int
    nsf_trades: int
    roi_per_trade: float
    win_rate: float
    avg_entry_price: float
    max_drawdown: float
    fold_metrics: list[dict[str, Any]]
    overfit_flags: tuple[str, ...]
```

---

## 17. 3-Fold Cross-Validation

Use chronological folds, not random folds, because market behavior is time-dependent.

For 7-14 days:

```text
fold 1: earliest third
fold 2: middle third
fold 3: latest third
```

Each fold should report:

- ROI per trade
- win rate
- average entry price
- trade count
- NSF rate
- unresolved rate
- max drawdown
- entry bucket breakdown
- time cohort breakdown

Parameter sets should pass CV only if:

- no fold has too few filled trades
- ROI is not concentrated in a single fold
- fold ROI variance is under configured threshold
- entry price and trade count are not wildly different across folds

---

## 18. Overfitting Checks

Initial checks:

| Flag | Rule |
| --- | --- |
| `LOW_SAMPLE` | Filled trades below minimum threshold |
| `FOLD_CONCENTRATION` | Most PnL comes from one fold |
| `HIGH_FOLD_VARIANCE` | Fold ROI variance exceeds threshold |
| `ENTRY_BUCKET_DEPENDENCE` | Profit exists only in one narrow entry bucket |
| `TIME_COHORT_DEPENDENCE` | Profit exists only in one time cohort |
| `CHECKPOINT_INSTABILITY` | `open` and `plus_60s` results diverge sharply |
| `NSF_DISTORTION` | Strategy looks good only because NSF removes bad trades |
| `UNRESOLVED_DISTORTION` | Too many unresolved trades to trust result |

The report should rank strategies/parameter sets by ROI only after excluding or flagging overfit candidates.

---

## 19. Live Dry-Run Parity

Dry-run live mode should produce the same schema as offline backtest:

```text
ReplayDecision-compatible decision event
SimulatedExecution-compatible execution event
Balance snapshot
Market/orderbook snapshot
Parity summary
```

Dry-run rules:

- Read real market/orderbook data.
- Read real wallet balance/allowance if available.
- Do not submit orders.
- Simulate whether order would have been sent.
- Simulate NSF from balance/allowance.
- Store local JSONL/Parquet events under `runtime/btc_auto/backtesting/live_dry_run/`.

Parity gate:

```text
abs(backtest_roi_per_trade - live_dry_run_roi_per_trade) <= 0.03
```

The gate should compare matching cohorts:

- same checkpoint policy
- same entry price buckets
- same time region
- same weekday/weekend type

If aggregate parity passes but key cohorts fail, deployment should remain blocked.

---

## 20. Reports

Each run writes:

```text
report.md
metrics.json
decisions.parquet or decisions.jsonl
executions.parquet or executions.jsonl
sweep_results.parquet or sweep_results.jsonl
```

Minimum `report.md` sections:

1. Run summary
2. Data coverage and quality flags
3. Aggregate ROI/EV/win-rate
4. Entry price bucket analysis
5. Checkpoint comparison: open vs plus_60s
6. Time cohort analysis
7. NSF analysis
8. 3-fold CV results
9. Overfitting flags
10. Live dry-run parity, when available
11. Deploy recommendation

Deploy recommendation values:

```text
PASS
BLOCKED_DATA_QUALITY
BLOCKED_PARITY
BLOCKED_OVERFIT
BLOCKED_LOW_SAMPLE
```

---

## 21. Quick Manual Test

Target: about 20 minutes on local infrastructure.

Command shape:

```bash
python scripts/btc_auto_backtest.py quick \
  --days 2 \
  --checkpoints both \
  --output runtime/btc_auto/backtesting/runs/quick
```

Quick test should:

- Load/fetch 1-2 days of BTC OHLCV.
- Load/fetch matching BTC 5m Polymarket markets.
- Replay both checkpoints.
- Use a small default parameter set.
- Write event-level outputs and a Markdown report.
- Fail fast if data cache cannot be built.

Acceptance for quick test:

- Produces decisions and executions files.
- Report includes entry bucket, checkpoint, NSF, and time cohort sections.
- No live submit call occurs.

---

## 22. Full Sweep

Target: about 2 hours on cached 7-14 day data.

Command shape:

```bash
python scripts/btc_auto_backtest.py sweep \
  --days 14 \
  --folds 3 \
  --grid configs/btc_auto_backtest_sweep.yaml \
  --output runtime/btc_auto/backtesting/runs/sweep_14d
```

Full sweep should:

- Reuse cache.
- Run grid search.
- Run 3 chronological folds per parameter set.
- Compute overfit flags.
- Rank candidates by ROI per trade after filters.
- Write `sweep_results` and `report.md`.

---

## 23. Testing Plan

Unit tests:

```text
tests/btc_auto/backtesting/test_replay_clock.py
tests/btc_auto/backtesting/test_data_cache.py
tests/btc_auto/backtesting/test_market_timeline.py
tests/btc_auto/backtesting/test_execution_simulator.py
tests/btc_auto/backtesting/test_settlement_resolver.py
tests/btc_auto/backtesting/test_metrics.py
tests/btc_auto/backtesting/test_validation.py
tests/btc_auto/backtesting/test_sweeps.py
```

Regression tests:

```text
tests/btc_auto/test_candidate_selector.py
tests/btc_auto/test_executor.py
tests/btc_auto/ml/test_backtester.py
```

Important test cases:

- open and plus_60s checkpoints are both emitted
- ask fill is preferred over mid/last fallback
- slippage buffer is applied only to fallback prices
- NSF is recorded as status, not exception
- unresolved markets are marked according to policy
- ROI formula handles 40c vs 57c entries correctly
- time cohorts are stable across timezone-aware datetimes
- 3-fold CV uses chronological splits
- overfit flags fire for low sample, fold concentration, checkpoint instability, and NSF distortion
- dry-run simulator never calls submit-order endpoint

---

## 24. Implementation Phases

### Phase 1: Core Backtest Data Model

- Add `src/btc_auto/backtesting/config.py`.
- Add event dataclasses.
- Add local output writer.
- Add replay clock.
- Add tests for config and checkpoints.

### Phase 2: Data Cache and Timeline

- Add BTC OHLCV cache loader.
- Add Polymarket market snapshot cache loader.
- Add resolution cache loader.
- Add `MarketTimeline` for checkpoint snapshots.
- Add data-quality flags.

### Phase 3: Pipeline Replay Adapter

- Add offline signal engine.
- Add offline market/price adapters.
- Wire `CandidateSelector` into replay.
- Record `ReplayDecision` for selected and skipped checkpoints.

### Phase 4: Execution Simulator

- Implement price resolution.
- Implement pragmatic fill fallback.
- Implement fee and NSF handling.
- Implement settlement/PnL.
- Write `SimulatedExecution` records.

### Phase 5: Metrics and Reports

- Add aggregate metrics.
- Add entry price buckets.
- Add checkpoint analysis.
- Add time cohorts.
- Add NSF analysis.
- Write Markdown report.

### Phase 6: Sweeps and CV

- Add parameter grid overlays.
- Add chronological 3-fold CV.
- Add overfitting flags.
- Add ranked sweep report.

### Phase 7: Dry-Run Parity

- Add read-only dry-run event recorder.
- Normalize dry-run decisions/executions into same schema.
- Add parity comparator.
- Add deploy gate status.

---

## 25. Acceptance Criteria

- A quick local run over 1-2 days completes and writes a report.
- A full cached run over 7-14 days supports multivariate sweeps and 3-fold chronological CV.
- Backtest records both `open` and `plus_60s` checkpoints.
- Backtest includes entry price, break-even win-rate, and ROI by entry bucket.
- Backtest includes US/Asian hours, weekday/weekend, and work-hour effects.
- NSF/insufficient-funds is represented as a first-class execution status.
- Dry-run live mode is read-only and does not submit orders.
- Dry-run live output can be compared with backtest using the same schema.
- Deployment recommendation is blocked unless ROI/EV per trade parity is within about 3 percentage points.
- Existing `src/btc_auto/ml/backtester.py` behavior remains intact.

---

## 26. Final Recommendation

Implement the backtester as a new `src/btc_auto/backtesting` package using the Pipeline Replay Backtester architecture.

This gives the best balance of:

- high live fidelity
- local-first iteration speed
- pragmatic data coverage
- explicit handling of entry price risk
- explicit NSF treatment
- robust cohort and overfit analysis
- a meaningful deploy gate based on ROI/EV parity

