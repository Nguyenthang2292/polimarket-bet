# Hedge Tab Design

## Status

Approved

## Scope

Add a new standalone **HEDGE tab** to the application. The tab combines a research pipeline
(multi-source weighted analysis) with hedge calculation and execution in a single three-step
operator workflow. A Quick Hedge shortcut runs all three steps with a single confirmation popup
for operators who need speed.

This document is design-only. It does not implement code.

## Understanding Summary

- The feature lives in a new dedicated **HEDGE tab**, not the SIG tab.
- Input is a `polymarket.com` market link (pasted manually or selected from the Find Live Bets scanner).
- The tab replicates the market link input, Find Live Bets scanner, and Check Time Left sections
  from the SIG and TP tabs.
- Research sources (Grok, Gemini Search, SerpAPI) are retained but Gemini dynamically assigns
  per-source weights and also acts as a meta-judge that produces an uncertainty score.
- The I-Ching section is removed entirely.
- A **Hedge Research Score (HRS)** formula combines research signals with the mathematical
  hedge profitability check to produce a final recommendation.
- The operator workflow is three explicit steps: Analyze → Hedge Calculation → Execute Hedge.
- A **Quick Hedge** button runs all three steps automatically and shows a summary popup before
  placing orders.

## Assumptions

- The linked market exposes enough metadata to map each displayed outcome to its tradable token ID.
- Execution quotes come from live CLOB data, not only static Gamma `outcomePrices`.
- A conservative fee estimate is derived from live fee-rate endpoints or a fallback reserve
  configured in code.
- Hedge Gap in the Find Live Bets scanner uses static `outcomePrices` (fast scan); live CLOB
  quotes are only fetched when the operator proceeds to Hedge Calculation.
- Check Time Left result is passed as context to the Gemini meta-judge; it is not a hard gate.
- The new tab reuses the background-thread and event-bus interaction pattern already used by
  Analyze and Check Time Left in the SIG panel.
- Event namespace `HEDGE_*` is kept separate from `MANUAL_SIGNAL_*`.
- The existing execution layer (order_builder, clob_client, partial-fill handling) is unchanged.

## Non-Goals

- Supporting 3-outcome or draw-inclusive markets.
- Auto-executing a hedge without operator confirmation.
- Auto-unwinding a partially filled hedge.
- Refactoring the entire existing execution pipeline into a generic strategy framework.
- Persisting hedge drafts or snapshots across app restarts.
- I-Ching confirmation.
- Fixed 60-20-20 source weights.

## Design Approaches

### Option 1: Copy-Paste SIG Panel and Extend

Duplicate `src/gui/panels/manual_signal.py`, strip I-Ching and sizing sections, then bolt on
hedge math and execution controls.

Pros:
- Fast to scaffold.

Cons:
- Duplicates panel infrastructure.
- Two panels diverge over time, creating maintenance burden.
- Does not encourage shared abstractions.

### Option 2: New HEDGE Panel Plus Dedicated Services (Chosen)

Create `src/gui/panels/hedge.py` as a thin panel. Extract reusable sub-widgets (market link
block, live bets scanner block, time-check block) into shared helpers. Add dedicated hedge
services for research orchestration, calculation, and execution.

Pros:
- Matches the repo pattern: thin panel, services do the work, event bus decouples threads.
- Reusable sub-widgets benefit both HEDGE and SIG panels.
- Each service (research, calculation, execution) is independently testable.

Cons:
- More files upfront, but each file has a single responsibility.

### Option 3: Fold Into a Unified Analysis Engine

Treat hedge as a strategy within a broader trading runtime shared with SIG and TP.

Pros:
- Best long-term unification.

Cons:
- Too much blast radius for the current request.

## Chosen Approach

Option 2.

## Proposed Architecture

### 1. HEDGE UI Layer

Add `src/gui/panels/hedge.py`.

Suggested UI elements:

**Market link block**
- `hg_link_input` — Polymarket URL input field
- `hg_link_status` — validation feedback label

**Find Live Bets block**
- `hg_elapsed_input`, `hg_momentum_input` — filter thresholds
- `hg_scan_btn` — trigger live scan
- `hg_scan_table` — results table with columns: market, elapsed %, momentum %, **Hedge Gap**
  (`1 - (price_a + price_b)`); rows sorted descending by Hedge Gap
- Clicking a row auto-populates `hg_link_input`

**Check Time Left block**
- `hg_time_check_btn`
- `hg_time_result_box` — period, minutes remaining, elapsed %, confidence

**Research block** (Step 1)
- Three source cards: Grok, Gemini Search, SerpAPI — each shows status / dynamic weight / winner / confidence
- `hg_analyze_btn` — triggers research pipeline
- `hg_hrs_result_box` — displays HRS score, recommendation label (Strong / Marginal / Exists / No Hedge), and per-source breakdown

**Hedge Calculation block** (Step 2)
- `hg_stake_input` — stake per outcome (USDC)
- Quick-set buttons: `hg_stake_1`, `hg_stake_5`, `hg_stake_10`, `hg_stake_100`; clicking replaces current value
- `hg_calculate_btn` — triggers hedge math; enabled only after a successful Analyze run
- `hg_calc_result_box` — displays:
  - market validity
  - total capital
  - outcome A: price, size, gross payout, net scenario
  - outcome B: price, size, gross payout, net scenario
  - fee reserve, slippage reserve
  - worst-case net, best-case net
  - combined recommendation (gate + HRS)

**Execute block** (Step 3)
- `hg_execute_btn` — enabled only when worst-case net > 0 and a valid calculation snapshot exists
- Button label communicates that the system will recalculate before placing orders
- `hg_alert_box` — high-visibility area for partial-fill or execution-blocked states

**Quick Hedge block**
- `hg_quick_btn` — runs Analyze → Hedge Calculation → confirmation popup → Execute in sequence
- Disabled if no valid market link is entered or stake is zero

The panel must not compute hedge math or place orders directly. It spawns background work and
reacts to event-bus payloads.

### 2. Research Orchestration Layer

Add `HedgeResearchOrchestrator`.

Responsibilities:
- Accept the resolved market and current time-check result.
- Run Grok, Gemini Search, and SerpAPI sources in parallel (reuse source implementations
  from `src/manual_signal/sources.py`).
- Pass all three raw results to a Gemini meta-judge call that:
  - Assigns a dynamic confidence weight to each source (B) based on recency, consistency, and
    source-type reliability for the given market.
  - Computes an `uncertainty_score` (0–1): high when sources disagree, low when consensus is
    strong (C).
  - Computes a `mispricing_symmetry` score (0–1): high when both outcomes are similarly
    mispriced relative to research probabilities, low when only one leg is divergent.
- Emit `HEDGE_RESEARCH_RESULT` with the weighted source breakdown and HRS inputs.

Gemini meta-judge prompt must include: raw source outputs, current market odds, time-check
result, and instructions to return structured JSON with per-source weights, uncertainty_score,
and mispricing_symmetry.

### 3. Hedge Research Score (HRS)

Computed from the Gemini meta-judge output:

```
HRS = uncertainty_score * 0.60 + mispricing_symmetry * 0.40
```

Recommendation mapping:

| Condition | Label |
|---|---|
| `worst_case_net <= 0` | No Hedge |
| `worst_case_net > 0` and `HRS >= 0.60` | Strong Hedge |
| `worst_case_net > 0` and `0.35 <= HRS < 0.60` | Marginal Hedge |
| `worst_case_net > 0` and `HRS < 0.35` | Hedge Exists (research does not support) |

HRS is informational — it does not block execution. The hard gate remains `worst_case_net > 0`.

### 4. Hedge Resolution Layer

Add `HedgeResolver` (reuses `ManualSignalHedgeResolver` logic from original design).

Responsibilities:
- Reuse `src/manual_signal/polymarket_link.py` for link validation and market lookup.
- Verify the market is exactly 2 outcomes; reject draw / three-way markets.
- Map each outcome label to the correct token ID.
- Return a normalised hedge market model.

### 5. Hedge Calculation Layer

Add `HedgeCalculator` (unchanged from original design).

Responsibilities:
- Fetch executable quotes for both outcomes from live CLOB data.
- Compute per-leg entry price and size from `stake_per_outcome`.
- Apply fee reserve and slippage reserve.
- Compute `net_if_a_wins`, `net_if_b_wins`, `worst_case_net`, `best_case_net`.
- Mark the snapshot executable only when `worst_case_net > 0`.

Calculation model (unchanged):

```
total_capital = 2 × stake_per_outcome

entry_price_i   = aggressive_buy_estimate_i
size_i          = stake_per_outcome / entry_price_i
gross_payout_i  = size_i

fee_reserve_total      = fee_reserve_a + fee_reserve_b
slippage_reserve_total = slippage_reserve_a + slippage_reserve_b

net_if_a_wins = gross_payout_a - total_capital - fee_reserve_total - slippage_reserve_total
net_if_b_wins = gross_payout_b - total_capital - fee_reserve_total - slippage_reserve_total

worst_case_net = min(net_if_a_wins, net_if_b_wins)
best_case_net  = max(net_if_a_wins, net_if_b_wins)
```

### 6. Hedge Execution Layer

Add `HedgeExecutionService` (unchanged from original design).

Responsibilities:
- Accept an operator request (manual Execute or Quick Hedge confirmation).
- Recalculate immediately before sending any order.
- Abort if recalculated `worst_case_net <= 0`.
- Place two aggressive buy legs sequentially with slippage-capped prices.
- Emit `HEDGE_PARTIAL_FILL_ALERT` if leg 1 succeeds and leg 2 fails; keep the filled leg open.

Reuses:
- `src/execution/order_builder.py`
- `src/execution/clob_client.py`

### 7. Quick Hedge Service

Add `QuickHedgeOrchestrator`.

Responsibilities:
- Accept a market link and stake value.
- Run `HedgeResolver` → `HedgeResearchOrchestrator` → `HedgeCalculator` in sequence.
- Emit `HEDGE_QUICK_PREVIEW` with the summary payload (worst_case_net, best_case_net, HRS,
  recommendation label).
- Wait for operator confirmation event `HEDGE_QUICK_CONFIRMED`.
- On confirmation, delegate to `HedgeExecutionService`.
- On cancellation, emit `HEDGE_QUICK_CANCELLED` and stop.

The panel shows a blocking confirmation popup on `HEDGE_QUICK_PREVIEW` and emits
`HEDGE_QUICK_CONFIRMED` or `HEDGE_QUICK_CANCELLED` based on operator input.

## Event Bus Design

```
HEDGE_SCAN_STARTED
HEDGE_SCAN_RESULT
HEDGE_SCAN_ERROR

HEDGE_TIME_CHECK_RESULT

HEDGE_RESEARCH_STARTED
HEDGE_RESEARCH_SOURCE_DONE      # emitted per source as they complete
HEDGE_RESEARCH_RESULT           # final HRS + weighted breakdown
HEDGE_RESEARCH_ERROR

HEDGE_CALC_STARTED
HEDGE_CALC_RESULT
HEDGE_CALC_ERROR

HEDGE_EXEC_STARTED
HEDGE_EXEC_RESULT
HEDGE_PARTIAL_FILL_ALERT
HEDGE_EXEC_ERROR

HEDGE_QUICK_PREVIEW             # triggers confirmation popup
HEDGE_QUICK_CONFIRMED           # operator approved in popup
HEDGE_QUICK_CANCELLED           # operator dismissed popup
```

## Execution Flows

### Manual Three-Step Flow

1. Operator pastes a Polymarket link or clicks a row in the scanner.
2. Operator sets stake per outcome.
3. Operator clicks **Analyze**.
4. Resolver validates the market and rejects any non-2-outcome market.
5. Research orchestrator runs Grok, Gemini Search, SerpAPI in parallel.
6. Gemini meta-judge assigns dynamic weights and computes uncertainty_score and
   mispricing_symmetry.
7. Panel shows HRS score and recommendation label.
8. Operator clicks **Hedge Calculation**.
9. Calculator fetches live quotes and computes worst_case_net.
10. Panel shows full calculation snapshot; Execute button is enabled only if
    `worst_case_net > 0`.
11. Operator clicks **Execute Hedge**.
12. Execution service recalculates using fresh quotes.
13. If no longer profitable, execution is blocked and the panel shows the new result.
14. If still profitable, leg 1 is placed.
15. If leg 1 fails, the hedge fails with no open leg.
16. If leg 1 fills, leg 2 is placed immediately.
17. If leg 2 fills, emit full success.
18. If leg 2 fails, keep leg 1 open, emit `HEDGE_PARTIAL_FILL_ALERT`, do not auto-unwind.

### Quick Hedge Flow

1. Operator sets market link and stake, then clicks **Quick Hedge**.
2. Resolver validates the market.
3. Research pipeline runs (steps 5–7 above).
4. Calculator runs (step 9 above).
5. Panel emits `HEDGE_QUICK_PREVIEW`; a popup displays:
   - worst-case net, best-case net
   - HRS score and recommendation label
   - fee reserve, slippage reserve
6. Operator clicks **OK** → `HEDGE_QUICK_CONFIRMED` → execution proceeds (steps 12–18 above).
7. Operator clicks **Cancel** → `HEDGE_QUICK_CANCELLED` → no orders placed.

## Operational Constraints

- Fail closed on timeouts, invalid market metadata, missing token mapping, stale quotes, or
  missing fee data.
- Recalc-before-execute is mandatory for both manual and Quick Hedge flows.
- Sequential leg placement is mandatory.
- Partial-fill handling must preserve the filled leg and clearly surface manual follow-up.
- The UI must display concrete USDC values, not only pass/fail badges.
- HRS score and per-source weights must be visible to the operator before Hedge Calculation.
- Gemini meta-judge must receive structured JSON instructions; its response must be parsed
  strictly and fail closed on parse errors.

## Testing Strategy

### Unit Tests

- 2-outcome acceptance and 3-outcome rejection
- Outcome label to token mapping
- HRS formula with fixture uncertainty_score and mispricing_symmetry values
- Worst-case net formula and reserve application
- Recalc-before-execute blocking behavior
- Partial-fill alert behavior
- Quick Hedge confirmation and cancellation paths
- Gemini meta-judge response parsing (valid JSON, malformed JSON, missing fields)

### GUI Tests

- Quick-set stake buttons replace input value
- Analyze button disables correctly during research run
- Hedge Calculation button is disabled until Analyze succeeds
- Execute button is disabled until a profitable calculation snapshot exists
- Quick Hedge popup appears with correct values
- Quick Hedge cancellation leaves no orders
- Partial-fill alert is rendered in the HEDGE panel
- Find Live Bets table shows Hedge Gap column sorted descending

### Integration Tests

- Successful profitable hedge via manual flow
- Successful profitable hedge via Quick Hedge flow
- Market moved between Analyze and Hedge Calculation (prices change)
- Market moved between Hedge Calculation and Execute (worst_case_net goes negative)
- First leg success / second leg failure (partial fill)
- Gemini meta-judge timeout (fail closed)

## Structured Review

### Skeptic / Challenger

- The biggest failure mode is incorrect outcome-to-token mapping. The implementation must
  never infer token order from display order without explicit metadata alignment.
- HRS is a soft signal computed from LLM output. If the Gemini meta-judge returns garbage
  JSON, the system must fail closed rather than defaulting to a high HRS.
- Mispricing_symmetry depends on research probabilities which are themselves uncertain.
  Calibration of 0.60/0.40 weights in the HRS formula should be validated against real
  historical data before being treated as fixed.
- "Market-like" execution on thin books can still cause failed or partial execution even when
  the calculation looked profitable.

### Constraint Guardian

- The calculator and execution service must use short timeouts and fail closed.
- This feature touches real-money logic and must emit pre-trade and post-trade logs with
  enough detail for incident review.
- Quick Hedge does not bypass recalc-before-execute.
- The HEDGE panel must keep using background execution and the event bus, not blocking the UI
  thread.

### User Advocate

- Find Live Bets Hedge Gap column must be sorted descending so the best opportunities appear
  first.
- The confirmation popup in Quick Hedge must show worst-case net and HRS in large text so the
  operator does not need to search for the critical numbers.
- Partial-fill state must be visually loud and immediately actionable.
- Recommendation labels (Strong Hedge / Marginal Hedge / Hedge Exists / No Hedge) must use
  distinct colors.

## Decision Log

- Decision: new standalone HEDGE tab instead of extending SIG tab.
  - Alternatives considered: add hedge block inside existing SIG tab.
  - Rationale: hedge workflow has its own research layer, formula, and execution flow that
    would make the SIG tab unwieldy. Separation keeps each tab focused.

- Decision: Gemini dynamically assigns per-source weights instead of fixed 60-20-20.
  - Alternatives considered: keep fixed weights.
  - Rationale: source reliability varies by market type and recency; Gemini can evaluate
    consensus quality at call time.

- Decision: Gemini also acts as meta-judge producing uncertainty_score and mispricing_symmetry.
  - Alternatives considered: compute these scores from raw source outputs deterministically.
  - Rationale: Gemini can reason over unstructured source outputs and live market context
    simultaneously, producing a richer signal than rule-based aggregation.

- Decision: HRS = uncertainty_score × 0.60 + mispricing_symmetry × 0.40.
  - Alternatives considered: single Gemini score; A-only mispricing signal; B-only uncertainty.
  - Rationale: uncertainty_score (B) is the leading indicator of hedge opportunity; mispricing_
    symmetry (A) validates leg quality. Combined with primary weight on B.

- Decision: HRS is informational, not a hard gate.
  - Alternatives considered: block execute if HRS < threshold.
  - Rationale: the mathematical profitability check is the correct hard gate; research signal
    informs the operator but must not override clear arbitrage.

- Decision: Find Live Bets adds a Hedge Gap column sorted descending.
  - Alternatives considered: separate hedge-specific scanner; filter to only show gap > 0.
  - Rationale: operator benefits from seeing all candidates ranked by gap without a hard filter
    hiding borderline opportunities.

- Decision: Quick Hedge shows a confirmation popup before executing.
  - Alternatives considered: fully automatic one-click (no popup); stop after calculate and
    require manual execute.
  - Rationale: one-click with no confirmation is too risky for real-money placement; the popup
    keeps speed while preserving an operator checkpoint.

- Decision: remove I-Ching from HEDGE tab.
  - Alternatives considered: keep as optional filter.
  - Rationale: hedge is a mathematical arbitrage workflow; I-Ching confirmation adds latency
    and is not relevant to the hedge decision model.

- Decision: place legs sequentially, not in parallel.
  - Alternatives considered: parallel placement.
  - Rationale: simpler state handling and clearer partial-fill control.

- Decision: if only one leg fills, keep it and raise a high-priority alert.
  - Alternatives considered: auto-unwind filled leg.
  - Rationale: matches the requested operator policy.

## Final Disposition

APPROVED

The design is acceptable for implementation. Key residual risks: outcome-to-token mapping
correctness, Gemini meta-judge JSON parsing robustness, HRS weight calibration, and
partial-fill visibility. These must be verified with tests before shipping.
