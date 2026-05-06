# Review: Nash Equilibrium Maker/Taker Policy (2026-05-06)

**Review date:** 2026-05-06
**Reviewed document:** `src/live_trading/docs/2026-05-06-section-5-nash-equilibrium-design.md`
**Reference spec:** `src/live_trading/docs/section-5-nash-equilibrium.md`

---

## Summary

This design is **ambitious and well-motivated** but has more gaps than the Bayesian design — 7 implementation-critical issues and 4 structural concerns. The poker-to-Polymarket analogy is sound, but several code paths ("apply_nash_assignment", taker price logic, frozen dataclass mutation, taker-fallback ratio recording) lack precise specifications. **Blocked on 3 issues, proceed with caution on the rest.**

| Dimension | Score (1-5) |
|---|---|
| Strategic Concept | 5 |
| Architecture | 4 |
| Integration Correctness | 3 |
| Edge Cases | 3 |
| Config / Operability | 4 |
| Testing Strategy | 4 |
| Implementation Readiness | 3 |

**Verdict: Needs iteration on 3 blocking issues + 4 material concerns before implementation.**

---

## 1. Strategic Concept — Excellent

### 1.1 The Poker Analogy Is Sound

The translation from poker bluff equilibrium to Polymarket roles is well-argued:

| Poker | Polymarket |
|---|---|
| Value bet | Maker (provide liquidity at fair-or-better price) |
| Caller | Taker (consume liquidity, pay spread) |
| Bluff | Contrarian trade (bet against crowd favorite) |

The source doc's Q4-2024 meta shift (from 60%+ taker optimal → 65-70% maker optimal) provides real market context for why this matters now.

### 1.2 Category-Specific Targets Are Well-Sourced

The 70/65/60 maker-target split (finance/sports/entertainment) maps directly to source doc tables. The rationale — professional MMs concentrate in finance, amateurs in entertainment — is consistent with the crowd regime model.

---

## 2. Architecture — Good, 1 Structural Issue

### 2.1 Strengths

**State outside DecisionEngine** — Same correct rationale as Bayesian design: `DecisionEngine` is per-candidate in both runtimes. `NashExecutionState` lives in the runtime.

**After I-Ching** — Placing Nash after I-Ching (line 654-658) is correct: vetoed trades should not consume ratio budget. I-Ching is an external signal, not a trading policy.

**Not a gate, a routing policy** — Nash doesn't replace EV/scoring/Kelly. It routes approved trades to maker vs taker path and throttles contrarian budget. Clean separation.

**Rolling assignment counts, not filled-trade counts** — Correct decision (line 143). Maker orders may remain open unfilled; counting only fills would bias the ratio toward taker.

**Taker fallback to maker** — EV check after executable price (lines 571-614) is the right safeguard. Taker intent doesn't guarantee taker execution if spread destroys edge.

### 2.2 Issue: `apply_nash_assignment()` Is Undefined

**Blocking.** The design references `apply_nash_assignment()` at line 220 and the flow at lines 218-228 shows:

```text
assignment = self._nash_policy.assign(...)
decision = apply_nash_assignment(decision, assignment)

if assignment.action == SKIP:
    publish SKIP with nash reason
    continue
```

But `apply_nash_assignment()` is **never defined**. This function must:

1. Copy all Nash metadata fields from `NashPolicyAssignment` onto `TradeDecisionEvent`
2. Handle the SKIP override: when `assignment.action == "SKIP"`, produce a `TradeDecisionEvent(action="SKIP", ...)` with Nash reasons
3. For ENTER: set `execution_role`, `execution_order_type`, `market_category`, and all `nash_*` ratio fields

Without this function specified, the integration point is a placeholder. The `TradeDecisionEvent` uses Pydantic `BaseModel`, so `model_copy(update={...})` would work — but the design must specify exactly which fields get mapped.

**Recommendation:** Add explicit `apply_nash_assignment()` definition to the design, with field-mapping table.

---

## 3. Integration — 4 Material Issues

### 3.1 Issue: `ExecutionQuote` Is Frozen — Cannot Be Extended In-Place

**Material.** `ExecutionQuote` at `src/execution/trade_executor.py:16-26` is:

```python
@dataclass(frozen=True)
class ExecutionQuote:
    token_id: str
    price: float
    tick_size: str = "0.01"
    ...
```

The design (lines 275-282) says to extend it with:
```python
execution_role: Literal["MAKER", "TAKER"] = "MAKER"
order_type: Literal["GTC", "GTD", "FAK", "FOK"] = "GTC"
post_only: bool = True
```

Adding defaulted fields to a frozen dataclass **works syntactically** — new fields with defaults don't break existing constructors. However, the quote resolver (`src/execution/quote_resolver.py:72-89`) creates `ExecutionQuote` with explicit keyword arguments. The new fields would not be set by the resolver unless explicitly added. The design says to make quote resolution "role-aware" — but this means the resolver must accept and pass through `execution_role`.

**Recommendation:** Either (a) remove `frozen=True`, or (b) specify that the Nash policy creates a new `ExecutionQuote` with overridden fields AFTER the resolver returns, not that the resolver itself becomes role-aware.

### 3.2 Issue: Taker Price Logic Requires Correction

**Blocking.** The design says (line 582):

```text
TAKER:
    price = best_ask + optional tick buffer, normalized to tick
```

This is **backwards for a BUY taker**. For a BUY order, you want to pay the lowest available ask. Adding a tick buffer to `best_ask` means you volunteer to overpay. The correct taker BUY price is:

```text
TAKER BUY:  price = best_ask (no buffer, or minus buffer for safety)
TAKER SELL: price = best_bid (no buffer, or plus buffer for safety)
```

The current codebase only places BUY orders (`order_side = "BUY"` at `trade_executor.py:105`). So taker price should be `best_ask` (or `best_ask + epsilon` where epsilon is minimal to ensure crossing). Adding a tick on top of best_ask is unnecessary and worsens execution.

For NO-side taker orders, the complement applies: NO best ask = `1.0 - YES best_bid`, which the existing `_resolve_top_of_book()` already computes correctly.

**Recommendation:** Change taker price to `best_ask` for BUY (and note that FAK at best_ask will fill against the lowest available resting order). Remove the "optional tick buffer" language.

### 3.3 Issue: Taker-Fallback Ratio Recording Is Incorrect

**Material.** When a taker attempt falls back to maker (lines 609-615), the flow is:

1. `NashPolicyAssignment` created with `execution_role="TAKER"`
2. Quote resolver tries taker price, EV too low → fallback to maker quote
3. Execution runs as maker
4. `self._nash_policy.record(assignment, result)` records `role=TAKER`

But the actual execution was **maker**. This corrupts the rolling ratio — the bot thinks it placed a taker trade but actually placed a maker trade. Over time, the observed taker ratio is inflated.

Since `NashPolicyAssignment` is `frozen=True`, you can't modify it post-fallback.

**Recommendation (3 options):**
- **Option A (preferred):** After fallback, create a new `NashPolicyAssignment` with `execution_role="MAKER"` and pass THAT to `record()`. The frozen dataclass forces a clean copy.
- **Option B:** Record based on `quote.execution_role` (the actual role used), not the assignment's intended role.
- **Option C:** Add a `fallback_role` field to `NashPolicyAssignment` and use it in `record()`.

### 3.4 Issue: Direct Execution Path Doesn't Pass `post_only`/`order_type`

**Pre-existing.** At `trade_executor.py:117`:
```python
result = await self.clob_client.post_signed_order(signed_order)
```

No `order_type` or `post_only` args are passed. The CLOB client defaults to `order_type="GTC"`, `post_only=False` — meaning the non-maker-manager path is effectively a taker-able limit order, NOT a post-only maker order. This is a pre-existing behavior that the Nash design should explicitly address: when Nash assigns `MAKER`, this path should be `post_signed_order(signed_order, order_type="GTC", post_only=True)`.

Additionally, the `_CLOBClientLike` protocol at line 34 only declares `post_signed_order(self, signed_order: Any) -> Any` — it doesn't include `order_type` or `post_only`. The Nash implementation needs to update this protocol.

**Recommendation:** Add updating the `_CLOBClientLike` protocol and the direct execution path to the implementation checklist.

---

## 4. Design Gaps — 4 Specific Concerns

### 4.1 Category Resolver: Sports-First Miscategorization

The resolver (lines 337-355) checks `sport` field FIRST. If `candidate.sport` is set for any market, it returns `"sports"` — even if the market text contains finance or entertainment keywords. Example: a Polymarket market for "Will a celebrity appear at the Super Bowl?" with `sport="football"` would be categorized as "sports" instead of "entertainment" (because `sport` check wins).

This is a v1 heuristic, which is fine, but the design should note that the order of checks matters and that `sport-first` may miscategorize 10-20% of markets.

### 4.2 No `record()` Call After Nash SKIP

The flow (line 228) shows `record()` only after successful execution:

```text
if assignment.action == SKIP:
    publish SKIP with nash reason
    continue
...
self._nash_policy.record(assignment, result)
```

The `continue` skips the `record()` call. So:
- Contrarian budget SKIPs → NOT recorded ✅ (correct: don't count blocked trades)
- Normal ENTER + execution → recorded ✅
- Taker fallback to maker → recorded with wrong role ❌ (Issue 3.3 above)

The design should explicitly state this is intentional: "Contrarian budget SKIPs do not count toward the rolling ratio."

### 4.3 Missing: `NashEquilibriumPolicy.assign()` Implementation Sketch

Unlike the Bayesian design which includes a detailed implementation sketch of `BayesianUpdater.update_signal()` (lines 430-500), the Nash design has only pseudocode for `assign()` (lines 533-549):

```text
if NASH_EQUILIBRIUM_ENABLED is false:
    role = MAKER
elif contrarian budget exhausted and not exceptional:
    action = SKIP
elif observed_maker_ratio < target_maker_ratio:
    role = MAKER
elif taker is allowed and signal is taker-worthy:
    role = TAKER
else:
    role = MAKER
```

The `assign()` method needs access to: `signal.edge_score`, `signal.final_confidence`, `candidate.spread`, `candidate.liquidity`, and the rolling state. But `TradeDecisionEvent` doesn't carry `edge_score` or `final_confidence` — those are computed inside `DecisionEngine.decide()` and stored only in the local `score` variable, not on the decision event.

**Recommendation:** Either (a) pass the `OpportunityScore` from `DecisionEngine` through to Nash, or (b) store `edge_score`/`final_confidence` on `TradeDecisionEvent`, or (c) compute them again in Nash from raw signal fields.

### 4.4 Twenty-Plus Config Fields But No `src/config.py` Integration

The Bayesian design uses `_float_env()` and `_str_flag()` helpers (consistent with the codebase). The Nash design defines ~20 env vars but doesn't mention adding them to `src/config.py`. The codebase pattern at `src/config.py` uses Pydantic `BaseSettings` with typed fields. Accessing all 20 via `os.getenv()` throughout `nash_equilibrium.py` would be inconsistent and untestable.

**Recommendation:** Add all Nash config fields to `src/config.py` following the existing pattern (e.g., `nash_equilibrium_enabled: bool = True`, `nash_finance_maker_target: float = 0.70`, etc.).

---

## 5. Schema Changes — Sound, With 1 Concern

### 5.1 `TradeDecisionEvent` Additions

The proposed optional fields (lines 249-261) are all `| None = None` or with defaults — they won't break existing callers. The validators (lines 263-269) are correct.

**Concern:** `nash_contrarian: bool = False` is a default-mutable-like concern for Pydantic. Since `bool` is immutable, `False` is fine as a default. But the same field on `NashPolicyAssignment` is `contrarian: bool` (no default). The inconsistency (`nash_contrarian` vs `contrarian`) is minor but worth cleanup.

### 5.2 `ExecutionQuote` Additions

Already discussed in Issue 3.1. Adding defaulted fields to a frozen dataclass is safe. The concern is integration.

---

## 6. Crowd Regime — Clever, With Calibration Caveat

The liquidity/spread-based regime detection (lines 399-413) is a creative v1 approach. The thresholds are reasonable:

| Regime | Liquidity | Spread | Maker Adjustment |
|---|---|---|---|
| Rational | ≥ 50,000 | ≤ 0.03 | +0.05 |
| Emotional | < 20,000 | ≥ 0.07 | -0.05 |
| Neutral | otherwise | otherwise | 0 |

However:
- A market can simultaneously have high liquidity AND wide spread (e.g., volatile macro event). The regime classification picks rational first (line 402-404), which may miscategorize.
- The 50k/20k liquidity thresholds are absolute, not relative. A market with $20,001 liquidity is "neutral" while $19,999 is "emotional" — the boundary is sharp.
- The open question (line 919) about using open order depth instead of top-level liquidity/spread is the right v2 concern.

---

## 7. Contrarian Logic — Well-Defined

### 7.1 Detection

The `market_favorite_side` + `market_favorite_gap` approach (lines 442-458) is clean:

```text
contrarian = decision.side != market_favorite_side AND gap >= 0.10
```

The 4 examples (lines 462-468) correctly illustrate all cases.

### 7.2 Budget

The `contrarian_cap = non_maker_budget` derivation with regime multipliers (0.70/1.00/1.15) correctly bounds bluff frequency. The exceptional edge bypass (line 496-497) preserves the ability to act on strong mispricings.

**Minor issue:** The contrarian cap clamp `[0.10, 0.45]` means the cap can never exceed 45%. But if `target_maker_ratio = 0.60` and `regime = emotional → non_maker_budget = 0.40 * 1.15 = 0.46`, which is clamped to 0.45. The design loses 1pp of budget. Harmless for v1.

---

## 8. Testing Strategy — Good, Missing 2 Scenarios

The 10 policy tests + 5 quote resolver tests + 5 trade executor tests + 5 runtime tests = 25 tests. This is thorough. Add:

- **Taker fallback records correct role** — Taker assigned, EV after executable price fails, fallback to maker → `record()` sees `execution_role="MAKER"` (validates fix for Issue 3.3).
- **Contrarian SKIP does not record** — Budget-exhausted SKIP → state unchanged (no entry in rolling window).

---

## 9. Implementation Checklist — 5 Missing Items

The checklist at lines 893-910 has 16 items. Add:

| # | Missing Item | Priority |
|---|---|---|
| C1 | Define `apply_nash_assignment()` with explicit field-mapping table | **Blocking** |
| C2 | Fix taker BUY price: use `best_ask`, not `best_ask + tick buffer` | **Blocking** |
| C3 | Handle taker-fallback ratio recording (create new assignment or use quote role) | **Blocking** |
| C4 | Add all Nash config fields to `src/config.py` (not just env vars) | High |
| C5 | Update `_CLOBClientLike` protocol to include `order_type`/`post_only` params | High |
| C6 | Update direct execution path (`trade_executor.py:107-117`) to pass `post_only`/`order_type` | High |
| C7 | Store `edge_score`/`final_confidence` on `TradeDecisionEvent` (or pass `OpportunityScore` to Nash) | Medium |
| C8 | Document sports-first category miscategorization risk | Low |

---

## 10. Summary of Blocking Issues

1. **`apply_nash_assignment()` undefined** — integration point is a placeholder. Need explicit function definition with field mapping.

2. **Taker BUY price logic reversed** — `best_ask + tick buffer` should be `best_ask`. A tick UP on the ask makes you overpay for no reason.

3. **Taker-fallback records wrong role** — `NashPolicyAssignment` is frozen, so fallback from TAKER to MAKER leaves the assignment with the wrong role for `record()`.

---

## 11. Material But Non-Blocking Concerns

1. **`ExecutionQuote` frozen** (Issue 3.1) — needs explicit handling, but adding defaulted fields to frozen dataclass works. The resolver integration needs specification.

2. **Direct execution path lacks `post_only`/`order_type`** (Issue 3.4) — pre-existing gap, exposed by Nash design. Must be addressed for maker orders to actually be post-only.

3. **No `edge_score`/`final_confidence` on `TradeDecisionEvent`** (Issue 4.3) — Nash needs these for taker-worthy evaluation but doesn't have them.

4. **Twenty configs not in `config.py`** (Issue 4.4) — inconsistent with codebase patterns.

---

## 12. Conclusion

The design correctly models the poker equilibrium concept and translates it cleanly to Polymarket execution policy. The category-specific maker targets, contrarian budget, crowd regime, and taker-fallback logic are all well-conceived.

However, 3 blocking issues (undefined `apply_nash_assignment`, reversed taker price, taker-fallback recording) and 4 material concerns (frozen dataclass integration, direct execution path, missing score fields, config integration) must be resolved before implementation begins. The design needs 1-2 more iteration passes to reach the precision level of the Bayesian design.
