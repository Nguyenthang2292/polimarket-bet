# Design: Open Position Thesis Revalidation

## Understanding Summary

- **What:** Add a live position management loop that revalidates open positions after they have been open for a configurable age, then closes profitable positions whose original trading thesis no longer passes the entry-quality checks.
- **Why:** The live bot currently validates EV, Bayesian-adjusted probability, information metrics, scoring, and risk before opening a position, but after entry it mainly relies on take-profit tiers. A position can remain open even after the signal has degraded, provided it has not reached a TP tier.
- **Who:** Live trading runtime operators and the automated headless runtime.
- **Key behavior:** If a position is older than `x`, re-run the thesis checks used for entry. If the checks fail and the estimated close P&L is positive, close the remaining position immediately.
- **Recommended `x`:** 30 minutes by default. This avoids churn from very fresh fills while still catching stale sports/news theses during the active trading window.
- **Explicit non-goals:** No stop-loss, no hedge logic, no replacement of take-profit tiers, no closing losing positions because the thesis failed, no closing manual/untracked wallet positions by default.
- **Scope of this document:** Design only. No runtime/code changes are included here.

## Assumptions

- The feature should be disabled by default and enabled with explicit config.
- Only positions opened by this live bot should be auto-managed by default. Untracked wallet positions are skipped unless a future config deliberately opts in.
- P&L must be based on an executable exit estimate, preferably best bid minus slippage reserve. Mark price alone is not enough for an immediate-close decision.
- Revalidation failures from enrichment/network/provider errors should not close positions. The feature closes only on a clean thesis rejection plus positive closeable P&L.
- Take-profit close and thesis-invalidated close must coordinate so the same token is not closed twice.
- Bayesian state should be shared or persisted enough that revalidation does not accidentally reset the model's evidence chain.

## Current State

Live entry flow is currently:

```text
fetch sports markets
-> time/liquidity/price filter
-> enrichment
-> BayesianUpdater
-> DecisionEngine.decide()
-> I-Ching filter
-> Nash assignment
-> quote resolver
-> TradeExecutor.execute_enter()
-> optional information ledger record
```

Relevant existing components:

- `src/live_trading/core/runtime_submodule/main.py` owns the main open-entry loop.
- `src/pipeline/decision_engine.py` contains EV gate, longshot gate, information gate integration, scoring, risk gate, and sizing.
- `src/pipeline/bayesian_updater.py` creates Bayesian posterior fields on `EnrichedSignalEvent`.
- `src/pipeline/information_gate.py` evaluates entropy, KL, and EV per share.
- `src/execution/position_take_profit_service.py` scans wallet positions and closes positions when TP tiers trigger.
- `src/execution/positions_api_provider.py` fetches authoritative open positions and attaches live orderbook quotes.
- `src/execution/market_close_executor.py` already supports immediate sell/close with FOK, IOC, and chunk fallback.
- `src/live_trading/information_ledger.py` records entry/execution/settlement for information-gated trades, but it is not yet a full open-position lifecycle source.

Gap:

- No component re-runs the entry thesis against already-open positions.
- Existing TP scanner computes P&L, but only closes based on profit thresholds/tiers.
- Existing `DecisionEngine.decide()` cannot be reused blindly for revalidation because it includes operational gates such as max open positions, daily loss, sizing, and entry-only execution policy.

## Non-Functional Requirements

**Performance**

- Position scan interval default: 60 seconds.
- Revalidation should process a bounded batch per cycle, default 5 positions.
- Enrichment must be rate limited and cached; a position should not trigger repeated full enrichment faster than the configured cooldown.
- P&L/quote checks must be local/in-process after the position provider has synced.

**Scale**

- Target current live usage: single runtime process, tens of open positions at most.
- The design should tolerate hundreds of wallet positions by filtering to tracked bot positions first and revalidating only due positions.

**Security and Safety**

- No new secrets.
- Do not close positions not known to be opened by the bot unless an explicit future config enables it.
- Every auto-close must include an auditable reason, metrics snapshot, and idempotency key.

**Reliability**

- Fail open for data uncertainty: missing candidate, stale quote, enrichment failure, Bayesian exception, or close coordinator contention should skip close for that cycle.
- Fail closed only for the entry thesis itself: if the revalidation has a valid fresh candidate/signal and the entry thesis fails, then the close rule can fire.
- Close attempts use the existing `MarketCloseExecutor` retry/fallback policy.

**Maintenance**

- Entry-thesis logic should be extracted into a reusable evaluator so entry and revalidation do not drift.
- TP logic stays focused on profit tiers; thesis revalidation remains a separate policy with explicit coordination.

## Design Approaches

### Option A: Add Revalidation Directly Into `PositionTakeProfitService`

The TP scanner already has positions, P&L rows, quote freshness, pending state, and close execution. It could call enrichment and entry gates before deciding whether to enqueue a full close.

Pros:

- Least new runtime plumbing.
- Reuses current close queue, cancellation state, and UI position rows.
- Easy to show revalidation state in the TP panel.

Cons:

- Mixes slow network enrichment into a fast TP scanner.
- Couples TP thresholds with thesis policy.
- Harder to share Bayesian state with live entry runtime.
- More risk of scan latency or retry loops affecting normal TP behavior.

Verdict: Not recommended as the primary design.

### Option B: Add A Dedicated `PositionThesisRevalidationService`

Create a new service responsible for:

- selecting tracked open positions,
- checking age and P&L,
- resolving the current market candidate,
- refreshing enrichment and Bayesian posterior,
- evaluating entry-thesis gates,
- requesting an immediate full close when the thesis fails and P&L is positive.

Pros:

- Clear ownership and testability.
- Keeps TP tier logic separate.
- Can run at a slower cadence than TP scanning.
- Can publish explicit thesis-revalidation events.
- Can coordinate with TP service through a small close guard/interface.

Cons:

- Requires new dependency wiring in GUI/headless startup.
- Needs a shared or reusable candidate/enrichment/Bayesian path.
- Needs explicit close coordination to avoid double-close.

Verdict: Recommended.

### Option C: Run Revalidation Inside `LiveTradingRuntime.run_cycle()`

Add a revalidation phase before new market enrichment in the main live cycle. It would reuse market fetch, enrichment, Bayesian updater, and candidate selection.

Pros:

- Reuses most live-entry dependencies.
- Easier to keep Bayesian state in one runtime instance.
- Avoids another long-running thread.

Cons:

- The live runtime currently skips new enrichment when open order limits are reached; revalidation must bypass that early return.
- Main scan cadence may be too slow or paused by entry controls.
- Requires passing wallet position provider and close executor into `LiveTradingRuntime`, which it does not currently own.

Verdict: Viable fallback, but less clean than Option B.

## Recommended Architecture

Use Option B with a small shared evaluator:

```text
PositionsApiProvider / WalletPositionProvider
  -> PositionThesisRevalidationService
      -> tracked-position resolver
      -> age gate
      -> fresh quote + profitable-close gate
      -> candidate resolver
      -> enrichment runner
      -> BayesianUpdater
      -> EntryThesisEvaluator
      -> close coordinator
      -> MarketCloseExecutor.close_position()
      -> events + ledger update
```

New conceptual components:

| Component | Responsibility |
|---|---|
| `PositionThesisRevalidationService` | Periodic orchestration loop for due open positions |
| `EntryThesisEvaluator` | Pure policy that evaluates entry thesis gates without sizing/execution-only gates |
| `TrackedPositionStore` | Maps bot entry decisions/executions to currently open token positions and opened time |
| `PositionCloseCoordinator` | Prevents TP and thesis-revalidation from closing the same token/market concurrently |
| `PositionThesisRevalidationEvent` payload | Observability event for pass/fail/close/skip states |

The service should be built in both GUI and headless paths only when enabled. In headless mode this belongs near `src/live_trading/headless_mod/tp.py`, because that startup path already constructs the position provider and close executor.

## Configuration

Add settings with conservative defaults:

```text
POSITION_REVALIDATION_ENABLED=false
POSITION_REVALIDATION_MIN_AGE_SEC=1800
POSITION_REVALIDATION_SCAN_INTERVAL_SEC=60
POSITION_REVALIDATION_MAX_PER_CYCLE=5
POSITION_REVALIDATION_ENRICHMENT_COOLDOWN_SEC=900
POSITION_REVALIDATION_REQUIRE_TRACKED_ENTRY=true
POSITION_REVALIDATION_MIN_PNL_USDC=0.05
POSITION_REVALIDATION_MIN_PNL_PCT=0.25
POSITION_REVALIDATION_SLIPPAGE_RESERVE_PCT=2.0
POSITION_REVALIDATION_ALLOW_STALE_QUOTE_CLOSE=false
POSITION_REVALIDATION_CLOSE_REASON=thesis_revalidation_failed_profit_exit
```

Default `x = 1800` seconds.

Rationale:

- 30 minutes is long enough for entry fills and initial price discovery to settle.
- 30 minutes is short enough for sports/live-event theses where injury, lineup, odds, or news changes can invalidate the signal quickly.
- Revalidation enrichment cooldown of 15 minutes prevents repeated expensive calls for the same token.
- Positive P&L buffer avoids closing for dust-level profits that can become negative after slippage.

## Position Tracking And Age

The feature needs a reliable `opened_at`.

Recommended tracking order:

1. Use the bot's recorded execution data from a live trade ledger.
2. If the information ledger is enabled, extend it or read from it for `decision.event_id`, `market_id`, `side`, `token_id`, `fill_price`, `fill_size`, and `created_at`.
3. If the information ledger is disabled, add a small `TrackedPositionStore` backed by SQLite under `runtime/live_position_state.sqlite3`.
4. Use provider first-seen time only as a non-authoritative fallback, not for auto-close by default.

Tracked record fields:

```text
id TEXT PRIMARY KEY
market_id TEXT NOT NULL
condition_id TEXT
token_id TEXT NOT NULL
side TEXT NOT NULL
entry_decision_id TEXT
entry_order_id TEXT
opened_at TEXT NOT NULL
entry_price REAL
entry_size REAL
entry_cost_usdc REAL
last_revalidated_at TEXT
last_revalidation_status TEXT
last_revalidation_reason TEXT
closed_at TEXT
close_reason TEXT
close_order_id TEXT
```

The store is not a replacement for settlement/calibration. It is a small lifecycle index that allows safe age checks and prevents closing unrelated wallet positions.

## Candidate Resolution

Revalidation must rebuild a current `MarketCandidateEvent`.

Resolution order:

1. Fetch current sports markets from `PolymarketClient.fetch_sports_markets()`.
2. Match by `token_yes`/`token_no` against the position token.
3. If token matching fails, match by `condition_id`.
4. Validate that the position side can be mapped to YES/NO.
5. Skip if no candidate can be resolved.

The current market probability must use live market data:

- For a YES position, use candidate `implied_prob_yes`.
- For a NO position, entry-thesis evaluator still receives YES probability, but side-specific EV must resolve to NO when posterior is below market.
- If the wallet provider has a fresher executable bid than candidate implied probability, use bid only for P&L/closeability, not for model-vs-market gate unless the candidate market price is stale or unavailable.

## Entry Thesis Evaluator

Do not call `DecisionEngine.decide()` as-is for position revalidation.

Extract or introduce `EntryThesisEvaluator` that evaluates:

- enrichment status,
- Bayesian posterior availability,
- information gate,
- EV gate,
- longshot/near-certainty gate,
- edge score gate,
- confidence gate.

Exclude from revalidation:

- max open positions,
- daily loss risk gate,
- bankroll/sizing,
- Kelly stake sizing,
- quote resolver minimum trade size,
- Nash maker/taker policy,
- I-Ching filter,
- order cap,
- signal API lock.

Reasoning:

- Those excluded gates decide whether opening a new position is operationally allowed.
- They do not say whether an already-open position's thesis remains valid.
- Including them would cause false exits, especially when the bot already has many open positions.

Evaluator output:

```text
approved: bool
reason: str
failed_gate: str | None
metrics:
  model_yes_probability
  market_yes_probability
  probability_source
  information_entropy_bits
  information_kl_bits
  information_ev_per_share
  edge_score
  final_confidence
  bayesian_prior_yes_probability
  bayesian_posterior_yes_probability
```

For entry, `DecisionEngine` can either keep using its current path or delegate its thesis portion to this evaluator. Delegation is preferable long term because it prevents gate drift.

## Revalidation Flow

Per scan cycle:

```text
sync open positions
-> load tracked entries
-> join tracked entries to current wallet positions by token_id
-> skip untracked positions by default
-> skip positions younger than POSITION_REVALIDATION_MIN_AGE_SEC
-> skip if already in TP/thesis close in-flight
-> compute estimated close P&L from executable bid
-> skip if estimated close P&L is not positive after buffer
-> resolve current candidate
-> enrich candidate
-> apply Bayesian update
-> evaluate entry thesis
-> if thesis passes: record pass and continue
-> if thesis fails: request immediate full close
-> record close attempt/result and publish events
```

Ordering matters:

- Check age before enrichment to avoid needless network calls.
- Check positive P&L before enrichment to avoid expensive revalidation for losing positions that cannot close under this rule.
- Check candidate and quote freshness before close.
- Run thesis gate before close so no close happens merely because a position is old and profitable.

## Positive P&L Gate

Close only when the position is profitably closeable, not merely marked profitable.

Recommended formula:

```text
reference_exit_price = best_bid
slippage_adjusted_exit_price = best_bid * (1 - slippage_reserve_pct / 100)
estimated_close_value = slippage_adjusted_exit_price * net_qty
estimated_close_pnl = estimated_close_value - cost_usdc
estimated_close_pnl_pct = estimated_close_pnl / cost_usdc * 100
```

Eligible for thesis-fail close only if:

```text
estimated_close_pnl >= POSITION_REVALIDATION_MIN_PNL_USDC
and estimated_close_pnl_pct >= POSITION_REVALIDATION_MIN_PNL_PCT
```

If `best_bid` is missing:

- Skip by default.
- Do not use `mark_price` for immediate close unless `POSITION_REVALIDATION_ALLOW_STALE_QUOTE_CLOSE=true`.
- If fallback is allowed, mark the close event with `stale_quote_used=true`.

## Close Execution

Close the full remaining position with existing execution infrastructure:

```text
MarketCloseExecutor.close_position(
    position,
    idempotency_key=f"thesis-revalidation:{token_id}:{cycle_id}",
    stale_quote_used=...,
    override_qty=position.net_qty,
)
```

Close reason:

```text
thesis_revalidation_failed_profit_exit
```

Before closing:

- Mark token and market as closing in `PositionCloseCoordinator`.
- Prevent TP service from also enqueuing this token.
- Prevent live entry runtime from opening another position on the same market while close is in-flight.

After closing:

- Publish close result event.
- Update `TrackedPositionStore`.
- If information ledger has the matching entry, record early close P&L using observed close payload only.
- Clear close coordinator state.

Partial fills:

- Treat any successful partial fill as progress.
- Keep the tracked position active if `fill_size < net_qty`.
- Let the next provider sync determine remaining quantity.
- Re-run eligibility on the remaining position in a future cycle.

## Coordination With Take Profit

The TP service and thesis revalidator both close positions. They need one shared view of in-flight closes.

Recommended interface:

```python
class PositionCloseCoordinator(Protocol):
    def is_token_closing(self, token_id: str) -> bool: ...
    def is_market_closing(self, market_id: str) -> bool: ...
    def try_acquire(self, token_id: str, market_id: str | None, reason: str) -> bool: ...
    def release(self, token_id: str, market_id: str | None) -> None: ...
```

Integration:

- TP service uses the coordinator before enqueueing a close.
- Revalidation service uses the same coordinator before immediate close.
- Live runtime receives a combined market-cancelling guard so it skips entry while any close is active.

This is better than relying only on separate local sets because the services can run in different threads.

## Observability

Publish events:

```text
POSITION_REVALIDATION_SKIPPED
POSITION_REVALIDATION_PASSED
POSITION_REVALIDATION_FAILED
POSITION_REVALIDATION_CLOSE_REQUESTED
POSITION_REVALIDATION_CLOSE_RESULT
```

Suggested payload fields:

```text
token_id
market_id
condition_id
side
age_sec
qty
cost_usdc
best_bid
estimated_close_pnl_usdc
estimated_close_pnl_pct
candidate_found
thesis_approved
failed_gate
reason
model_yes_probability
market_yes_probability
information_entropy_bits
information_kl_bits
information_ev_per_share
edge_score
final_confidence
close_order_id
close_success
close_error
```

Logs should use structured names:

```text
position_revalidation.scan_started
position_revalidation.position_skipped
position_revalidation.thesis_passed
position_revalidation.thesis_failed
position_revalidation.close_requested
position_revalidation.close_result
position_revalidation.close_coordination_conflict
```

Metrics:

- positions scanned,
- due positions,
- skipped untracked,
- skipped young,
- skipped no positive P&L,
- skipped quote stale,
- candidate resolution failures,
- enrichment failures,
- thesis pass count,
- thesis fail count,
- close attempts,
- close successes,
- close failures.

## Error Handling

| Condition | Behavior |
|---|---|
| Position provider sync fails | Skip cycle, publish warning |
| Position is untracked | Skip by default |
| Position age missing | Skip by default |
| Position younger than threshold | Skip |
| Missing best bid | Skip unless stale quote close explicitly enabled |
| Estimated P&L not positive after buffer | Skip |
| Candidate not found | Skip and retry later |
| Enrichment fails | Skip and retry after cooldown |
| Bayesian updater fails | Skip close, log warning |
| Entry thesis evaluator raises | Skip close, log error |
| Thesis passes | Keep position open |
| Thesis fails and P&L positive | Request immediate full close |
| Close coordinator busy | Skip, retry next cycle |
| Close execution partial fill | Record result, re-evaluate remaining later |
| Close execution fails | Preserve tracked state and retry only if still eligible next cycle |

The central safety rule:

```text
Data uncertainty never triggers a close.
Only a clean thesis rejection plus positive closeable P&L triggers a close.
```

## Testing Strategy

Unit tests:

- `EntryThesisEvaluator` approves when information/EV/score gates pass.
- `EntryThesisEvaluator` rejects on EV gate failure.
- `EntryThesisEvaluator` rejects on information gate failure.
- `EntryThesisEvaluator` rejects on Bayesian posterior making EV non-positive.
- Operational gates such as max open positions do not affect revalidation.
- P&L gate uses best bid and slippage reserve.
- P&L gate rejects mark-only profit when best bid is missing.
- Age gate rejects positions younger than 30 minutes.
- Untracked positions are skipped by default.

Service tests:

- Old tracked profitable position with failed thesis calls `close_position()`.
- Old tracked losing position with failed thesis does not close.
- Old tracked profitable position with passing thesis does not close.
- Stale quote does not close by default.
- Candidate resolution works by token id and condition id.
- Close coordinator conflict prevents duplicate close.
- Partial close result leaves position eligible for future sync.
- Enrichment failure records skip, not close.

Integration tests:

- Headless builder wires revalidation service only when enabled.
- Combined close guard blocks live entry while thesis close is in-flight.
- Information ledger early-close update uses observed close result only.
- Control config can toggle the feature without restart if runtime supports dynamic config.

Regression tests:

- Existing TP tier behavior is unchanged when revalidation is disabled.
- Existing live entry tests are unchanged when revalidation is disabled.
- `DecisionEngine.decide()` behavior remains backward compatible if the thesis evaluator is extracted.

## Rollout Plan

1. Add config fields and `.env.example` documentation.
2. Add `EntryThesisEvaluator` with tests, preserving existing `DecisionEngine` behavior.
3. Add tracked position persistence or extend current ledger access for open-position lifecycle.
4. Add `PositionCloseCoordinator`.
5. Add `PositionThesisRevalidationService` in disabled-by-default mode.
6. Wire service into GUI/headless startup behind `POSITION_REVALIDATION_ENABLED`.
7. Publish events and metrics.
8. Add integration tests for profitable thesis-fail close and no-close safety cases.
9. Run in shadow mode first if desired by adding a temporary config:

```text
POSITION_REVALIDATION_SHADOW_ONLY=true
```

Shadow mode is optional, but recommended for the first live session because it verifies candidate matching, enrichment cost, and false-positive rate without sending close orders.

## Decision Log

| Decision | Alternatives Considered | Rationale |
|---|---|---|
| Default minimum age is 30 minutes | 10 minutes, 60 minutes | 10 minutes risks churn after entry; 60 minutes can be too slow for sports/news markets |
| Revalidation closes only profitable positions | Close losing thesis-fail positions too | User request explicitly requires `pnl > 0`; stop-loss is separate risk policy |
| Use a dedicated service | Put logic inside TP service or live runtime cycle | Cleaner ownership and avoids mixing slow enrichment with fast TP scans |
| Extract entry-thesis evaluator | Reuse `DecisionEngine.decide()` directly | Direct reuse would include operational gates and create false exits |
| Skip untracked positions by default | Manage every wallet position | Prevents the bot from closing manual or externally opened positions |
| Use executable bid with slippage reserve for P&L | Use mark price or current value | Immediate close needs closeable profit, not theoretical mark profit |
| Fail open on data errors | Close on stale/missing data if old and profitable | Safety: uncertainty should not trigger sell orders |
| Coordinate close attempts through shared coordinator | Independent service-local sets | Prevents double-close between TP and thesis revalidation |

## Open Questions For Implementation

- Should the information ledger become the single tracked-position store, or should the position revalidator use a separate lightweight store?
- Should revalidation run in true shadow mode for the first deployment even when enabled?
- Should `POSITION_REVALIDATION_REQUIRE_TRACKED_ENTRY=false` ever be allowed in production, or only in tests/manual recovery?
- Should I-Ching be excluded permanently from revalidation? Recommended answer: yes, because it is an entry admission filter, not a thesis persistence signal.

## Acceptance Criteria

- With feature disabled, live trading and TP behavior are unchanged.
- With feature enabled, old tracked profitable positions are revalidated no more often than the configured cooldown.
- A clean EV/information/Bayesian/score failure closes the full remaining position only when estimated close P&L is positive after slippage reserve.
- Losing positions are never closed by this feature.
- Untracked positions are never closed by default.
- TP close and thesis close cannot operate on the same token concurrently.
- Every revalidation close has a structured event, close reason, metrics snapshot, and idempotency key.
