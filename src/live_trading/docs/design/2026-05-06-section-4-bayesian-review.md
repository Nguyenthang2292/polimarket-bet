# Review: Section 4 — Bayesian Probability Updating

**Date:** 2026-05-06
**Reviewer:** Claude (Sonnet 4.6)
**Scope:** Design evaluation + implementation conformance check

---

## Design Assessment

**Verdict: Solid**

The design is internally consistent and well-scoped for a v1. Key strengths:

- Clear layering: updater runs before `DecisionEngine`, never inside it. No state leakage between candidates.
- SHA256 dedup prevents the compounding trap (same evidence applied twice → false certainty accumulation).
- Reliability exponent `adjusted_lr = raw_lr ** reliability` is symmetric for YES/NO evidence and degrades gracefully: `reliability=0` → posterior equals prior; `reliability=1` → posterior equals raw model.
- Market anchor gap warning without auto-reset is the right v1 call — a large prior-market gap is exactly where opportunity lives; silently resetting would destroy edge.
- Single-update cap is correctly placed after LR calculation but before state write.

**Design artifact:** `BayesianUpdateResult` includes `reason: str | None = None` in the design sketch, but reasoning lives in `DecisionEngine` reason strings. Implementation correctly omitted it.

---

## Math Verification (Design Example)

| Step | Formula | Value |
|---|---|---|
| prior_odds | 0.35 / 0.65 | 0.5385 |
| model_odds | 0.60 / 0.40 | 1.5000 |
| raw_lr | 1.5 / 0.5385 | 2.7857 |
| reliability | 0.50×0.80 + 0.25×0.70 + 0.25×0.75 | 0.7625 |
| adjusted_lr | 2.7857 ^ 0.7625 | 2.184 |
| posterior_odds | 0.5385 × 2.184 | 1.176 |
| posterior_yes | 1.176 / 2.176 | **0.5404** ✅ |

---

## Implementation Checklist

| Item | Status | Location |
|---|---|---|
| All 11 Bayesian fields on `EnrichedSignalEvent` | ✅ | `schemas.py:41-52` |
| Probability fields validate `[0,1]` | ✅ | `schemas.py:74-89` |
| LR fields validate positive | ✅ | `schemas.py:91-95` |
| `bayesian_update_count` validates non-negative | ✅ | `schemas.py:98-101` |
| `_effective_yes_probability()` helper | ✅ | `decision_engine.py:50-53` |
| `_probability_source()` helper | ✅ | `decision_engine.py:56-57` |
| `_raw_model_yes_probability()` helper | ✅ (bonus) | `decision_engine.py:60-63` — not in design, good addition |
| Missing probability SKIP before EV/longshot | ✅ | `decision_engine.py:116-136` |
| Bayesian reason string emitted (non-SKIP) | ✅ | `decision_engine.py:141-163` |
| EV gate uses `_effective_yes_probability` | ✅ | `decision_engine.py:169` |
| EV reason includes `probability_source` + `raw_model_yes` | ✅ | `decision_engine.py:183-189` |
| Longshot gate uses effective probability | ✅ | `decision_engine.py:217` |
| Longshot reason includes `probability_source` | ✅ | `decision_engine.py:236-245` |
| Score gate uses effective probability | ✅ | `decision_engine.py:275` |
| Score gate reason includes `probability_source` | ✅ | `decision_engine.py:288` |
| Kelly win_prob uses effective probability | ✅ | `decision_engine.py:396-400` |
| `_publish_paper_signal_event` includes all Bayesian fields | ✅ | `decision_engine.py:571-584` — all 11 fields + `effective_yes_probability` |
| `BayesianUpdater.update_signal()` formula | ✅ | `bayesian_updater.py:236-319` |
| Duplicate evidence protection (SHA256) | ✅ | `bayesian_updater.py:263-279` |
| Duplicate path preserves LR/reliability from `last_result` | ✅ (improvement) | Design sketch omitted LR in duplicate path |
| Single-update cap | ✅ | `bayesian_updater.py:285` |
| Posterior clamped to `[BAYES_MIN_PROB, BAYES_MAX_PROB]` | ✅ | `bayesian_updater.py:286` |
| Weight normalization | ✅ | `bayesian_updater.py:71` |
| Invalid weights fall back to defaults | ✅ | `bayesian_updater.py:64-70` |
| Market anchor gap warning | ✅ | `bayesian_updater.py:254-261` |
| `posterior_from_likelihood()` pure helper | ✅ | `bayesian_updater.py:91-101` — with divide-by-zero guard |
| `BayesianStateStore` push / get / prune | ✅ | `bayesian_updater.py:187-229` |
| `BayesianStateStore.last_result` field | ✅ (addition) | Not in design; enables LR preservation in duplicate path |
| `BayesianUpdateResult.reason` field | ❌ (design artifact) | Not behaviorally needed; reason belongs in `DecisionEngine` |

---

## Test Coverage Gaps

### Updater unit tests — 9 of 16 design cases covered

| Design # | Description | Status |
|---|---|---|
| 1 | Exact likelihood formula: prior=0.35, p_yes=0.70, p_no=0.25 → 0.6012 | ✅ |
| 2 | Inferred LR full reliability (reliability=1.0) → posterior equals raw model | ✅ |
| 3 | Reliability shrinks update: 0 < reliability < 1 → posterior between prior and raw model | ❌ |
| 4 | Negative evidence moves down: prior 0.60, model 0.40 → posterior below 0.60 | ❌ |
| 5 | Single-update cap applies | ✅ |
| 6 | Duplicate evidence does not compound | ✅ |
| 7 | Two different hashes compound: second update starts from first posterior | ❌ |
| 8 | Missing predicted probability passes through | ✅ |
| 9 | State prune removes stale market | ✅ |
| 10 | Invalid/clamped probabilities stay finite | ✅ |
| 11 | Reliability boundary extremes (0.0 preserves prior) | ✅ |
| 12 | Implied probability edge clamping: 0.0 and 1.0 do not throw | partial (covered by test #10) |
| 13 | TTL reset allows same evidence to update again after state expiry | ❌ |
| 14 | Repeated strong updates never push stored posterior outside bounds | ❌ |
| 15 | Invalid reliability weights fall back (negative case tested; zero-sum case missing) | partial |
| 16 | Market anchor warning: large gap emits metadata without resetting state | ❌ |

### DecisionEngine integration tests — 2 of 7 design cases covered

| Design # | Description | Status |
|---|---|---|
| 1 | EV gate blocks when posterior below threshold but raw model would pass | ❌ |
| 2 | Scoring uses posterior (`implied_prob_grok == posterior`) | ✅ |
| 3 | Kelly win_prob uses posterior (Bayesian signal path) | ❌ |
| 4 | `PAPER_SIGNAL_EVENT` payload contains all Bayesian fields | ❌ |
| 5 | Missing probability skips consistently; `confidence_score` not used as probability | ✅ |
| 6 | EV/longshot/score reasons contain `probability_source=bayesian` vs `probability_source=raw` | ❌ |
| 7 | Paper runtime integration (end-to-end with updater) | ❌ |

---

## Summary

Implementation is **faithful to the design** with no behavioral deviations. The formula, dedup logic, cap, clamping, weight normalization, and all reason strings are correctly implemented. Two improvements over the design sketch: `_raw_model_yes_probability()` helper and LR preserved in duplicate path via `last_result`.

Test coverage covers core happy paths and critical edge cases (dedup, cap, zero reliability, clamping, prune) but is missing **12 of 23** design-specified cases:

- **Updater:** negative evidence, compounding chain, TTL reset + re-apply, repeated-update posterior bound, zero-sum weight fallback, anchor gap metadata
- **Integration:** EV gate with Bayesian path, Kelly with Bayesian path, `PAPER_SIGNAL_EVENT` payload fields, reason string `probability_source=`, paper runtime end-to-end
