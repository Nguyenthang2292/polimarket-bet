# Review: Bayesian Updating Design (2026-05-05)

**Review date:** 2026-05-06
**Reviewed document:** `src/live_trading/docs/2026-05-05-section-4-bayesian-updating-design.md`
**Reference spec:** `src/live_trading/docs/section-4-bayesian-updating.md`

---

## Summary

This is a **solid, pragmatic v1 design**. All architectural decisions (state outside DecisionEngine, inferred likelihood ratio, hash-based deduplication) are well justified and compatible with current constraints. A few mathematical nuances and integration issues warrant attention before implementation.

| Dimension | Score (1-5) |
|---|---|
| Mathematics | 4 |
| Architecture | 5 |
| Integration | 4 |
| Edge Cases | 4 |
| Config / Operability | 5 |
| Testing Strategy | 4 |
| Implementation Checklist | 4 |

**Verdict: Ready to implement with 3 caveats noted below.**

---

## 1. Mathematical Soundness

### 1.1 Verified Correct

**Boundary conditions confirmed:**
- `reliability = 1.0` → `adjusted_lr = raw_lr` → `posterior_odds = model_odds` → `posterior = raw_model_yes`
- `reliability = 0.0` → `adjusted_lr = 1` → `posterior = prior`

**Example trace-checked (4 decimal precision):**

| Step | Computed | Document | Match |
|---|---|---|---|
| `prior_odds = 0.35 / 0.65` | 0.53846 | 0.5385 | ✓ |
| `model_odds = 0.60 / 0.40` | 1.50000 | 1.5000 | ✓ |
| `raw_lr = 1.5000 / 0.5385` | 2.7857 | 2.7857 | ✓ |
| `adjusted_lr = 2.7857 ^ 0.7625` | 2.1845 | 2.1830 | ~ (rounding) |
| `posterior_odds = 0.5385 * 2.1830` | 1.1756 | 1.1755 | ~ (rounding) |
| `posterior = 1.1755 / 2.1755` | 0.54026 | 0.5403 | ✓ |

`posterior_from_likelihood()` helper and `P(H|E)` formula are textbook-correct.

### 1.2 Caveat: Inferred LR Is a Heuristic, Not True Bayesian Updating

The design infers the likelihood ratio from `model_odds / prior_odds`. However, `predicted_yes_probability` is **P(H | all evidence)**, not a likelihood `P(E | H)`. What the v1 approach actually does is:

> Shrink the model's probability estimate toward the prior by a reliability exponent, dressed in Bayesian odds-space notation.

This is a **confidence-weighted blend** between model and market, not a true evidence-to-posterior pipeline. The design acknowledges this in the Future Extension section, but the mathematical rationale section should be more explicit.

**Recommendation:** Add an explicit note in the "Inferred Likelihood Ratio For Current Schema" section:

```text
NOTE: This v1 approach treats predicted_yes_probability as if it were
a fully-updated posterior given all current evidence. The inferred LR
therefore measures "how much the model disagrees with the prior" rather
than "how diagnostic the evidence is."  It is a pragmatic approximation.
True Bayesian updating requires explicit P(E|H) / P(E|not H) fields
(see Future Extension).
```

---

## 2. Architectural Design

### 2.1 Strengths

**State outside DecisionEngine** — Correct decision. Live runtime constructs a fresh `DecisionEngine` for each candidate at `src/live_trading/runtime.py:760-765`. Paper runtime does the same at `src/paper_trading/runtime.py:487-493`. Per-candidate state would be lost immediately.

**Duplicate evidence hash** — Critical safeguard. Without it, every scan re-applies the same LR, compounding the update for identical evidence. The priority order (`raw_payload_ref` → `raw_analysis` → structured fallback) is well-chosen.

**Fail open** — The `BayesianUpdater` is not a gate and never returns SKIP. If it raises, the original signal passes through unchanged. Correct philosophy: don't block the pipeline on a v1 feature.

**Not a gate** — The updater only modifies probability; gates downstream consume the result. Gate order (fetch → enrich → Bayesian → EV → longshot → score → risk → sizing) is correctly specified.

### 2.2 Issues

**a) Anchor risk when market price moves significantly between scans**

The design chains `posterior_yes` as the prior for the next update. If the market price moves substantially (e.g., 0.35 → 0.70 due to breaking news) between scans, the bot remains anchored to its old posterior. The EV gate still compares posterior vs current market price, so trades can still occur — but Kelly sizing uses the stale posterior as `win_prob`, leading to potentially incorrect position sizes.

**Mitigation for v2:** Optional "reset prior to market price when |posterior - market_price| > threshold" or at minimum a warning log.

**b) Reliability weights are arbitrary**

`0.50 * confidence_score + 0.25 * agreement_ratio + 0.25 * source_quality` has no empirical basis. No env vars exposed to tune these weights. Currently hardcoded.

**c) SHA256 16-char prefix**

Collision probability with 64-bit space is negligible for this use case (tens to hundreds of markets). Full 64-char digest costs nothing. Not a blocker.

---

## 3. Integration Analysis

### 3.1 Pre-existing Bug in `decision_engine.py`

The current code has an inconsistency in how `predicted_yes_probability` is consumed:

```python
# decision_engine.py lines 100-102:
predicted_yes_probability = signal.predicted_yes_probability       # ← stored in variable
if predicted_yes_probability is None:
    predicted_yes_probability = signal.confidence_score or 0.5     # ← fallback to variable
agreement_ratio = signal.agreement_ratio if signal.agreement_ratio is not None else 0.5

# Line 107 — EV gate uses signal.predicted_yes_probability DIRECTLY (NOT the variable):
model_probability = signal.predicted_yes_probability               # ← BUG: ignores fallback

# Line 156 — Longshot gate, same bug:
model_probability = signal.predicted_yes_probability               # ← BUG: ignores fallback

# Line 214 — Scoring uses the fallback variable (correct):
score = self._scorer.compute(
    ...
    implied_prob_grok=predicted_yes_probability,                   # ← OK: uses variable
    ...
)

# Lines 334, 338 — Kelly uses the fallback variable (correct):
win_prob = predicted_yes_probability                               # ← OK: uses variable
```

**Effect:** When `predicted_yes_probability is None`, the EV gate and longshot gate will skip entirely (the `if model_probability is None` branch on lines 108-112), while scoring and Kelly silently fall back to `confidence_score or 0.5`. This is inconsistent.

**Impact of the Bayesian design change:** When all probability reads are unified through `_effective_yes_probability(signal)`, the EV and longshot gates will see `None` (same as before) and continue to skip. The behavior does not regress, but the inconsistency between gates persists. The implementation should either:

1. **Option A (recommended):** Also unify the fallback — when `_effective_yes_probability` returns `None`, apply `confidence_score or 0.5` consistently for all gates.
2. **Option B:** Document that the skip behavior is intentional and remove the fallback from scoring/Kelly too.

**Recommendation:** Add an explicit item to the implementation checklist documenting this behavior change decision.

### 3.2 Missing Checklist Items

The design specifies (line 515): *"Publish structured fields in paper/live signal event payloads when present."* But `_publish_paper_signal_event()` (lines 462-500 of `decision_engine.py`) has a hardcoded flat dict. The checklist does not include updating this method. Add:

- [ ] **Update `_publish_paper_signal_event()`** to include Bayesian metadata fields when present on the signal.

### 3.3 Paper Runtime Enrichment Method

Paper runtime uses `self._enrichment_service.process(candidate)` (line 468), while live runtime uses `self._enrichment_service.enrich_only(candidate)` (line 712). Need to confirm both return `EnrichedSignalEvent` with all fields required by `BayesianUpdater` (`predicted_yes_probability`, `confidence_score`, `agreement_ratio`, `source_quality`, `raw_payload_ref`, `raw_analysis`). Add verification item to checklist.

### 3.4 Reason String Consistency

The EV gate reason strings (line 124-128) currently format `model_yes={model_probability:.3f}`. After the change, this should reflect the probability actually used (posterior if available), or at minimum the reason string should distinguish between raw and posterior. The design specifies a separate Bayesian reason string format (line 510) but does not specify how downstream gate reason strings should be updated. Clarify.

---

## 4. Edge Case Analysis

| Edge Case | Handling | Assessment |
|---|---|---|
| `implied_prob_yes = 0` or `1` | Clamp to `[BAYES_MIN_PROB, BAYES_MAX_PROB]` before odds math | OK |
| `raw_model_yes = 0` or `1` | Clamp to `[BAYES_MIN_PROB, BAYES_MAX_PROB]` | OK — but preserve raw in `base_predicted_yes_probability` |
| `predicted_yes_probability is None` | Pass through unchanged | OK |
| `enrichment_status != "success"` | Pass through unchanged | OK |
| Duplicate evidence hash | No compound, no increment | OK |
| Single update > cap | Clamp + `capped=true` | OK |
| Updater exception | Fail open — log warning, pass through | OK |
| Market state expires via TTL, then reappears with same evidence | State reset → `last_evidence_hash=None` → evidence re-applied | **Correct behavior** (not a duplicate after reset) |
| `implied_prob_yes` could be `None`? | Schema defines as `float`, not `Optional` | Low risk, but defensive `or 0.5` wouldn't hurt |
| `posterior_yes` drifts to extreme (0.01 or 0.99) | Clamp in `BayesianMarketState` or updater each cycle | **Not explicitly addressed** — after many updates, posterior could hit boundary. Add periodic clamp or document that operator bounds handle this |

### Missing: Market State Clamp on Every Cycle

After many updates accumulating in one direction, `posterior_yes` could reach `0.99` (or `0.01`). On the next cycle, `prior_odds = 0.99/0.01 = 99`, and even a mild LR could produce numerically unstable odds. The `_clamp_probability` is applied to `raw_model_yes` and `implied_prob_yes` but not explicitly to the posterior stored in `BayesianMarketState`. The implementation should ensure `posterior_yes` is always clamped to `[BAYES_MIN_PROB, BAYES_MAX_PROB]` before storage, not just before use as a prior.

---

## 5. Configuration Review

All defaults are well-rationalized:

| Config | Default | Rationale | Assessment |
|---|---|---|---|
| `BAYES_RELIABILITY_MAX=0.85` | 0.85 | Prevent single enrichment from fully replacing prior | Conservative but appropriate for v1 |
| `BAYES_MAX_SINGLE_UPDATE_PP=0.25` | 0.25 | Aligns with source doc example (35%→60.1% = +25pp) | Good upper bound |
| `BAYES_STATE_TTL_SEC=3600` | 3600 | 1 hour — active markets stay updated, dormant reset | Reasonable |
| `BAYES_UPDATE_LOG_SIZE=20` | 20 | Debug history without memory leak | Reasonable |
| `BAYES_MIN_PROB=0.01` / `BAYES_MAX_PROB=0.99` | 0.01 / 0.99 | Prevent division by zero in odds math | Textbook-safe bounds |

---

## 6. Testing Strategy Review

### 6.1 Existing 10 focused tests — All valuable

Tests 1-10 cover the critical paths: exact formula, boundary reliability, negative evidence, capped updates, dedup, compounding, pass-through, TTL pruning, and division-by-zero safety.

### 6.2 Missing test scenarios

- **Test 11: Reliability boundary extremes** — `reliability = 0.85` (max) should produce posterior strictly between prior and model (not equal to model). `reliability = 0.0` (min) should produce posterior exactly equal to prior.
- **Test 12: Implied probability edge clamping** — `implied_prob_yes = 0.0` or `1.0` should be clamped to `0.01` / `0.99` before odds math without throwing.
- **Test 13: Rapid same-evidence across TTL boundary** — Evidence hash persists across state reset → update applied twice (once before TTL, once after). This is correct behavior but worth documenting as a test.

### 6.3 Integration tests — Coverage OK

The 4 integration tests (EV gate uses posterior, Scoring uses posterior, Kelly uses posterior, payload includes fields) are well-scoped. Consider adding:

- **Test 5: Paper runtime integration** — Verifies the same integration point in paper mode works correctly with `process()` (not `enrich_only()`).

---

## 7. Implementation Checklist — Gaps

The design checklist (lines 602-618) has 17 items. The following should be added:

| # | Missing Item | Priority |
|---|---|---|
| C1 | Update `_publish_paper_signal_event()` in `decision_engine.py` to include Bayesian fields in the payload dict | High |
| C2 | Verify paper runtime enrichment (`process()`) returns `EnrichedSignalEvent` with all fields needed by `BayesianUpdater` | High |
| C3 | Document behavior change: EV/Longshot gate fallback differs when unified under `_effective_yes_probability` | Medium |
| C4 | Clamp `posterior_yes` stored in `BayesianMarketState` to `[BAYES_MIN_PROB, BAYES_MAX_PROB]` on every write | Medium |
| C5 | Ensure Bayesian reason string is emitted in logs (the design specifies a format at line 510 but the implementation sketch has no logging call) | Low |
| C6 | Update EV/longshot/score gate reason strings to indicate when posterior (vs raw model) is being used | Low |

---

## 8. Three Caveats for Implementation

### Caveat 1: Be explicit about the heuristic nature of inferred LR

The document should clearly state in Section "Inferred Likelihood Ratio For Current Schema" that this is a pragmatic approximation, not true Bayesian updating. The Future Extension section already points to the ideal path; just make the v1 limitation explicit.

### Caveat 2: Document the EV/Longshot fallback behavior change

When all probability reads are replaced with `_effective_yes_probability(signal)`, the EV and longshot gates' fallback behavior changes implicitly. Decide whether to also unify the fallback (`confidence_score or 0.5`) across all gates or to remove it entirely, and document the decision.

### Caveat 3: Add payload update and paper runtime verification to the checklist

The design specifies Bayesian metadata in event payloads but the implementation checklist does not include the `_publish_paper_signal_event()` update. The paper runtime uses a different enrichment method and needs explicit verification.

---

## 9. Future Concerns (Non-blocking)

1. **Multiple evidence types per scan** — Currently the updater processes one `EnrichedSignalEvent` per market per scan. If enrichment later produces multiple evidence items per scan (e.g., separate SERP + Grok + Gemini results), a loop or multi-evidence aggregator would be needed.

2. **Correlated evidence** — The inferred LR approach treats model output as independent evidence, but successive enrichment results on the same market may be correlated (e.g., same news article picked up by SERP and Gemini). The reliability shrink partially mitigates this but doesn't fully account for correlation.

3. **Explicit likelihood v2** — The Future Extension section (lines 622-637) is well-scoped. When prompt changes are allowed, adding `evidence_label`, `p_evidence_if_yes`, and `p_evidence_if_no` fields to the enrichment schema would enable true Bayesian updating through the already-prepared `posterior_from_likelihood()` helper.

4. **Market price re-anchoring** — Consider a configurable threshold where `|posterior - current_market_price| > RESET_THRESHOLD` triggers a prior reset to market price, preventing stale beliefs from driving sizing decisions.

5. **Reliability weight tuning via env vars** — Expose the `0.50/0.25/0.25` weights as env vars (`BAYES_WEIGHT_CONFIDENCE`, `BAYES_WEIGHT_AGREEMENT`, `BAYES_WEIGHT_SOURCE_QUALITY`) for operator tuning without code changes.

---

## 10. Conclusion

The design is **implementation-ready** with strong architecture, appropriate safeguards (dedup, fail-open, caps), clean separation of concerns, and thorough testing strategy. The 3 caveats above are documentation/clarification items, not design flaws. Proceed with implementation.
