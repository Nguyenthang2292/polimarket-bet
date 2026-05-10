# Design: Open Position Thesis Revalidation Without LLM Calls

## Purpose

This is a cost-controlled replacement for the original open-position thesis revalidation design.

The original design revalidates a profitable open position by refreshing enrichment and then running the thesis gates again. That path can call Gemini Search, Gemini text extraction, and Grok fallback/extraction. This design keeps the same safety goal but removes all LLM/provider calls from the revalidation pipeline.

Hard rule:

```text
Position revalidation MUST NOT call Gemini, Grok, EnrichmentService, DataGatherer, SignalExtractor, DualSignalExtractor, or any provider-backed LLM/search client.
```

## Goals

- Revalidate open positions without any Gemini/Grok API cost.
- Preserve the safety behavior: never close on uncertainty; close only when an already-profitable position has a deterministic thesis invalidation.
- Use data already captured at entry plus current market/quote data.
- Keep take-profit logic separate.
- Keep revalidation useful in `shadow_only` mode without spending provider quota.

## Non-Goals

- No fresh news/sentiment/web research during revalidation.
- No replacement for the main entry enrichment pipeline.
- No stop-loss behavior.
- No closing losing positions.
- No management of untracked/manual wallet positions by default.

## Key Design Change

Revalidation no longer asks, "Would the bot enter this market now after fresh enrichment?"

It asks a narrower deterministic question:

```text
Given the thesis snapshot captured at entry, has the current market moved enough that the original edge is gone or reversed, while the position is profitably closeable?
```

This means revalidation is a stale-thesis and edge-decay detector, not a fresh-research engine.

## Data Sources

Allowed sources:

- `InformationTradeLedger` entry record.
- Stored entry signal/decision snapshot.
- Current wallet positions from `PositionsApiProvider`.
- Current market candidate from `PolymarketClient.fetch_sports_markets()`.
- Current executable quote fields from the position provider, especially `best_bid`.
- Existing local Bayesian/information/scoring math, if it can run from stored values.

Forbidden sources in revalidation:

- `EnrichmentService.enrich_only()`
- `DataGatherer.gather()`
- `GeminiTextClient`
- `RotatingGeminiClient`
- `GrokClient`
- `GrokWebClient`
- `GeminiWebClient`
- `SignalExtractor`
- `DualSignalExtractor`
- Provider mesh Gemini/Grok adapters

## Entry Snapshot

At entry time, persist enough signal data to re-evaluate deterministic thesis decay later.

Minimum snapshot fields:

```text
market_id
condition_id
token_id
side
entry_price
entry_size
entry_cost_usdc
entry_market_yes_probability
entry_model_yes_probability
entry_probability_source
entry_confidence_score
entry_agreement_ratio
entry_source_quality
entry_edge_score
entry_final_confidence
entry_information_entropy_bits
entry_information_kl_bits
entry_information_ev_per_share
entry_bayesian_prior_yes_probability
entry_bayesian_posterior_yes_probability
opened_at
```

Recommended storage:

- Extend `information_trade_ledger` instead of adding a second state store.
- If a separate `TrackedPositionStore` is kept, it must duplicate these fields from the ledger at entry time.

Current `InformationTradeLedger` already stores several required fields: `p_market`, `p_model`, `entropy_bits`, `kl_bits`, `ev_per_share`, `fill_price`, `fill_size`, `created_at`, `last_revalidated_at`, and close metadata. It should be extended for confidence/score/source-quality values if the no-LLM evaluator needs them.

## Revalidation Evaluator

Introduce a separate evaluator:

```text
CachedEntryThesisEvaluator
```

It does not accept `EnrichedSignalEvent`. It accepts:

```text
EntrySignalSnapshot
CurrentMarketSnapshot
CurrentPositionSnapshot
```

Output:

```text
approved: bool
reason: str
failed_gate: str | None
metrics:
  side
  entry_price
  current_exit_bid
  current_market_yes_probability
  entry_model_yes_probability
  original_edge
  current_edge
  edge_decay
  estimated_close_pnl
  estimated_close_pnl_pct
  data_source: "entry_snapshot"
```

The evaluator is pure and deterministic. It must not perform I/O.

## Deterministic Gates

The revalidator should close only when all close preconditions pass and at least one deterministic invalidation gate fails.

Preconditions:

```text
position is tracked
position age >= POSITION_REVALIDATION_MIN_AGE_SEC
position is not already closing
best_bid is available, unless stale quote fallback is explicitly enabled
estimated close P&L >= POSITION_REVALIDATION_MIN_PNL_USDC
estimated close P&L pct >= POSITION_REVALIDATION_MIN_PNL_PCT
entry snapshot is complete enough to evaluate
```

Invalidation gates:

1. **Edge Decay Gate**

For a YES position:

```text
entry_edge = entry_model_yes_probability - entry_market_yes_probability
current_edge = entry_model_yes_probability - current_market_yes_probability
```

For a NO position:

```text
entry_edge = entry_market_yes_probability - entry_model_yes_probability
current_edge = current_market_yes_probability - entry_model_yes_probability
```

Fail when:

```text
current_edge <= POSITION_REVALIDATION_MIN_REMAINING_EDGE_PP
```

2. **Edge Reversal Gate**

Fail when the current market probability has moved against the held side enough to erase the original directional thesis:

```text
current_edge < 0
and abs(current_edge) >= POSITION_REVALIDATION_REVERSAL_BUFFER_PP
```

3. **Adverse Move From Entry Gate**

Fail when the current market probability moved against the held side by more than a configured threshold:

```text
YES: current_market_yes_probability - entry_market_yes_probability >= adverse_move_pp
NO:  entry_market_yes_probability - current_market_yes_probability >= adverse_move_pp
```

4. **Information EV Decay Gate**

If `entry_information_ev_per_share` is stored, compute a current EV approximation using the entry model probability and current market price. Fail when:

```text
current_ev_per_share <= POSITION_REVALIDATION_MIN_REMAINING_EV
```

This gate must be skipped, not failed, if the stored entry snapshot lacks enough values.

## Revalidation Flow

Per scan cycle:

```text
sync open positions
-> load tracked ledger rows
-> join ledger rows to wallet positions by token_id
-> skip untracked positions by default
-> skip if shadow-only/action mode says observe only
-> skip positions younger than POSITION_REVALIDATION_MIN_AGE_SEC
-> skip if token/market already closing
-> compute estimated close P&L from best_bid
-> skip if close is not profitably executable
-> resolve current candidate/market probability
-> load entry signal snapshot from ledger
-> evaluate deterministic no-LLM thesis gates
-> if thesis passes: record pass and continue
-> if thesis fails:
     if shadow_only: record would_close and continue
     else: acquire close coordinator and close full remaining position
-> record result and publish events
```

The omitted steps are intentional:

```text
no enrich candidate
no Gemini Search
no Gemini synthesis
no Gemini extraction
no Grok fallback
no Bayesian update from new provider evidence
```

## Shadow Mode

`POSITION_REVALIDATION_SHADOW_ONLY=true` should still run the deterministic no-LLM evaluator.

In shadow mode:

- It may sync positions.
- It may load ledger snapshots.
- It may compute P&L.
- It may resolve current market probability.
- It may evaluate deterministic gates.
- It must not close orders.
- It must not call enrichment or LLM providers.

Shadow output should record:

```text
status=WOULD_PASS | WOULD_CLOSE | SKIPPED
reason
failed_gate
estimated_close_pnl
current_edge
```

This makes shadow mode useful for false-positive measurement without spending Gemini/Grok quota.

## Configuration

Keep existing config:

```text
POSITION_REVALIDATION_ENABLED=false
POSITION_REVALIDATION_MIN_AGE_SEC=1800
POSITION_REVALIDATION_SCAN_INTERVAL_SEC=60
POSITION_REVALIDATION_MAX_PER_CYCLE=5
POSITION_REVALIDATION_REQUIRE_TRACKED_ENTRY=true
POSITION_REVALIDATION_MIN_PNL_USDC=0.05
POSITION_REVALIDATION_MIN_PNL_PCT=0.25
POSITION_REVALIDATION_SLIPPAGE_RESERVE_PCT=2.0
POSITION_REVALIDATION_ALLOW_STALE_QUOTE_CLOSE=false
POSITION_REVALIDATION_CLOSE_REASON=thesis_revalidation_failed_profit_exit
POSITION_REVALIDATION_SHADOW_ONLY=true
```

Replace enrichment cooldown with deterministic cadence controls:

```text
POSITION_REVALIDATION_MIN_RECHECK_SEC=900
POSITION_REVALIDATION_MIN_REMAINING_EDGE_PP=0.01
POSITION_REVALIDATION_REVERSAL_BUFFER_PP=0.01
POSITION_REVALIDATION_ADVERSE_MOVE_PP=0.05
POSITION_REVALIDATION_MIN_REMAINING_EV=0.0
POSITION_REVALIDATION_REQUIRE_COMPLETE_ENTRY_SNAPSHOT=true
```

Deprecate for this design:

```text
POSITION_REVALIDATION_ENRICHMENT_COOLDOWN_SEC
```

If retained temporarily for backward compatibility, rename its runtime meaning to `min_recheck_sec` and do not use it to guard provider calls.

## Safety Rules

- Missing entry snapshot means skip, not close.
- Missing current market candidate means skip, not close.
- Missing executable bid means skip, unless stale quote fallback is explicitly enabled.
- Negative or dust P&L means skip.
- A close requires deterministic thesis failure plus positive closeable P&L.
- A data freshness issue is never a close reason.
- Shadow mode is observe-only.

Central rule:

```text
No fresh provider evidence means no fresh-provider failure modes. Revalidation can only act on market movement against the stored entry thesis.
```

## Observability

Use explicit structured logs:

```text
position_revalidation.scan_started
position_revalidation.position_skipped
position_revalidation.snapshot_loaded
position_revalidation.thesis_passed
position_revalidation.thesis_failed
position_revalidation.shadow_would_close
position_revalidation.close_requested
position_revalidation.close_result
```

Add a guardrail metric:

```text
position_revalidation.llm_calls_total
```

Expected value:

```text
0
```

If the metric increments, treat it as a regression.

Also emit:

```text
position_revalidation.provider_call_blocked
```

only if defensive code detects an attempted call to enrichment/LLM dependencies.

## Implementation Plan

1. Add `EntrySignalSnapshot` and `CurrentPositionSnapshot` dataclasses.
2. Extend `InformationTradeLedger.record_entry_decision()` to persist confidence, agreement, source quality, edge score, final confidence, and probability source if available.
3. Add `CachedEntryThesisEvaluator` with no I/O and no provider dependencies.
4. Update `PositionThesisRevalidationService` to remove `enrichment_service` and `bayesian_updater` from the required constructor path.
5. Replace `enrich_only(candidate)` with ledger snapshot loading.
6. Keep current position provider and close executor wiring.
7. Make `shadow_only` evaluate deterministic gates but skip close execution.
8. Add a regression test that fails if revalidation calls `EnrichmentService.enrich_only()`.
9. Add telemetry assertions for `llm_calls_total == 0`.

## Testing Strategy

Unit tests:

- `CachedEntryThesisEvaluator` approves when current edge remains above threshold.
- It rejects when edge decays below threshold.
- It rejects when edge reverses beyond buffer.
- It skips/returns indeterminate when the entry snapshot is incomplete.
- YES and NO side edge math are both covered.

Service tests:

- Shadow-only profitable thesis-fail records `WOULD_CLOSE` without calling close executor.
- Non-shadow profitable thesis-fail calls `close_position()`.
- Losing thesis-fail does not close.
- Missing entry snapshot does not close.
- Missing best bid does not close by default.
- Revalidation never calls `enrichment_service.enrich_only`.
- Revalidation never constructs Gemini/Grok clients.

Integration tests:

- Headless wiring can build revalidation without an enrichment service dependency.
- TP close coordinator still prevents duplicate closes.
- Control config can turn shadow mode on/off.

Regression tests:

- Main entry enrichment remains unchanged.
- Take-profit behavior remains unchanged when revalidation is disabled.
- `position_revalidation.llm_calls_total` stays zero during a revalidation cycle.

## Acceptance Criteria

- Revalidation pipeline has no runtime dependency on Gemini, Grok, `EnrichmentService`, `DataGatherer`, or signal extractors.
- Shadow mode produces useful pass/fail/would-close telemetry without provider calls.
- A profitable close can happen only from deterministic edge decay/reversal against the stored entry thesis.
- Data uncertainty never triggers a close.
- The main entry pipeline still uses its existing enrichment path.

## Decision Log

| Decision | Alternatives Considered | Rationale |
|---|---|---|
| Use stored entry snapshot | Fresh enrichment on every revalidation | Eliminates Gemini/Grok cost and provider failure modes |
| Evaluate edge decay/reversal | Re-run full entry thesis with fresh LLM signal | Revalidation should detect stale original edge, not re-research the market |
| Keep shadow mode active but no-LLM | Disable shadow mode entirely | Shadow mode remains useful for calibration when it is free |
| Extend ledger | Add separate snapshot DB | Ledger already ties entry, execution, settlement, and revalidation records |
| Skip on missing data | Close on incomplete evidence | Safety: uncertainty must not create sell orders |
