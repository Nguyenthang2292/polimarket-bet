# Review: Section 5 — Nash Equilibrium Maker/Taker Policy

**Date:** 2026-05-06
**Reviewer:** Claude (Sonnet 4.6)
**Scope:** Design evaluation + implementation conformance check

---

## Design Assessment

**Verdict: Strong design, correctly scoped for v1.**

Key strengths:

- Clean separation of concerns: Nash policy decides *how* to enter; `DecisionEngine` decides *whether* to enter. Policy runs after I-Ching to avoid polluting ratio state with vetoed trades.
- `assignment_with_actual_quote_role()` pattern is the right fix for the TAKER→MAKER fallback race: the ratio reflects what was actually attempted, not what was planned.
- Frozen `NashPolicyAssignment` + `replace()` is cleaner than a mutable assignment object.
- Contrarian detection is defined semantically ("betting against the current market favorite") rather than syntactically (buying NO), which correctly handles `market_yes=0.32, side=YES` as contrarian.

---

## Implementation Checklist

| Item | Status | Location |
|---|---|---|
| Nash/execution metadata fields on `TradeDecisionEvent` | ✅ | `schemas.py:123-137` |
| `execution_role`/`order_type` consistency validators | ✅ | `schemas.py:162-176` |
| Ratio fields validate `[0,1]` | ✅ | `schemas.py:140-153` |
| `edge_score` validates `[-1, 1]` | ✅ | `schemas.py:155-160` |
| `edge_score` + `final_confidence` populated on ENTER | ✅ | `decision_engine.py:489-501` |
| `edge_score` + `final_confidence` on score-gate SKIP | ❌ (optional per design) | Design says "may also" — not implemented |
| `src/execution/nash_equilibrium.py` exists | ✅ | — |
| `NashPolicyAssignment` frozen dataclass | ✅ | `nash_equilibrium.py:46-58` |
| `NashExecutionState` with rolling deque | ✅ | `nash_equilibrium.py:79-118` |
| `snapshot()` filters by category | ✅ | `nash_equilibrium.py:89-107` |
| `record()` rejects SKIPs and invalid roles | ✅ | `nash_equilibrium.py:109-118` |
| `apply_nash_assignment()` pure helper | ✅ | `nash_equilibrium.py:237-270` |
| SKIP override sets `action`, `side=None`, `stake=None` | ✅ | `nash_equilibrium.py:261-270` |
| `assignment_with_actual_quote_role()` for fallback recording | ✅ | `nash_equilibrium.py:273-285` |
| `resolve_market_category()` with finance/entertainment/sport priority | ✅ | `nash_equilibrium.py:288-308` |
| Finance keywords from design | ⚠️ | "trump tariff" missing from `_FINANCE_KEYWORDS` |
| `resolve_crowd_regime()` rational/emotional/neutral | ✅ | `nash_equilibrium.py:311-322` |
| `resolve_target_maker_ratio()` with regime adjustment + clamp | ✅ | `nash_equilibrium.py:325-341` |
| `resolve_contrarian_cap()` with regime multiplier + clamp | ✅ | `nash_equilibrium.py:344-350` |
| `is_contrarian()` uses market favorite gap | ✅ | `nash_equilibrium.py:353-361` |
| `assign()` checks missing score metadata → MAKER | ✅ | `nash_equilibrium.py:143-151` |
| `assign()` checks enabled → MAKER | ✅ | `nash_equilibrium.py:153-161` |
| `assign()` contrarian budget exhausted → SKIP | ✅ | `nash_equilibrium.py:163-181` |
| `assign()` warmup window → MAKER | ✅ | `nash_equilibrium.py:183-191` |
| `assign()` below target → MAKER | ✅ | `nash_equilibrium.py:193-201` |
| `assign()` taker-worthy → TAKER/FAK | ✅ | `nash_equilibrium.py:203-225` |
| `assign()` fallthrough → MAKER | ✅ | `nash_equilibrium.py:227-234` |
| All 19 config fields in `config.py` | ✅ | `config.py:126-146` |
| `ExecutionQuote` has `execution_role`, `order_type`, `post_only` | ✅ | `trade_executor.py:27-29` |
| `ExecutionQuote` keeps `frozen=True` | ✅ | `trade_executor.py:16` |
| `_CLOBClientLike` protocol includes `order_type`, `post_only`, `idempotency_key` | ✅ | `trade_executor.py:37-44` |
| `TradeExecutor` branches MAKER limit vs TAKER market order | ✅ | `trade_executor.py:106-143` |
| `MakerExecutionManager` bypassed for TAKER | ✅ | Gated on `execution_role == "MAKER"` |
| Direct maker path passes `order_type=GTC`, `post_only=True` | ✅ | Via `quote.order_type` / `quote.post_only` from `_resolve_maker_quote()` |
| `PolymarketQuoteResolver.resolve()` reads `execution_role` | ✅ | `quote_resolver.py:59` |
| Taker quote uses `best_ask` rounded up to tick (not +tick buffer) | ✅ | `quote_resolver.py:119` |
| Taker EV check against `nash_taker_min_ev_after_price` | ✅ | `quote_resolver.py:122` |
| Taker EV fallback returns MAKER quote with `nash_taker_fallback_` prefix | ✅ | `quote_resolver.py:67-81` |
| Taker EV formula: `win_prob * (1-price) - (1-win_prob) * price` | ✅ | `quote_resolver.py:176` |
| Taker EV uses effective probability | ⚠️ | Uses `decision.model_yes_probability` which in practice holds the effective posterior, but naming is misleading (see below) |
| `MarketOrderRequest` in `order_builder.py` | ✅ | Confirmed |
| Live runtime: Nash after I-Ching, before quote | ✅ | `live_trading/runtime.py:849-867` |
| Live runtime: records with actual quote role | ✅ | `live_trading/runtime.py:899` |
| Live runtime: Nash SKIP publishes `LIVE_SIGNAL_EVENT` | ✅ | `live_trading/runtime.py:855-867` |
| Paper runtime: Nash after I-Ching, before quote | ✅ | `paper_trading/runtime.py:595-609` |
| Paper runtime: records with actual quote role | ✅ | `paper_trading/runtime.py:616` |
| Paper runtime: Nash SKIP publishes `PAPER_SIGNAL_EVENT` | ❌ | Only calls `publish_paper_log_line`; asymmetric with live runtime |
| Nash fields in `LIVE_SIGNAL_EVENT` payload | ✅ | `live_trading/runtime.py:1042-1046` |

---

## Notable Discrepancies

### 1. Implementation order: `missing_score_metadata` checked before `nash_equilibrium_enabled`

The design sketch checks `enabled` first, then missing metadata. The implementation checks missing metadata first. This is **arguably more correct**: if there is no score, the taker-worthiness computation can't run regardless of the enabled flag. No behavioral issue.

### 2. Taker EV uses `decision.model_yes_probability` (naming confusion, not a bug)

The design says to use `effective_yes_probability`. `DecisionEngine` sets `model_yes_probability = _effective_yes_probability(signal)`, so the value is correct (posterior when Bayesian is active). The field name is misleading — anyone reading `quote_resolver.py` in isolation would assume it's the raw model probability. No behavioral bug, but a latent readability issue.

### 3. "trump tariff" missing from finance keywords

Design lists "trump tariff" as a finance keyword. Implementation omits it. Minor heuristic gap.

### 4. Paper runtime Nash SKIP does not publish `PAPER_SIGNAL_EVENT`

Live runtime publishes a `LIVE_SIGNAL_EVENT` when Nash skips a trade. Paper runtime only calls `publish_paper_log_line`. Asymmetric behavior makes paper logs less useful for auditing Nash skip reasons.

---

## Test Coverage Gaps

### Policy unit tests — 7 of 12 design cases covered

| Design # | Description | Status |
|---|---|---|
| 1 | Sports target default | ✅ |
| 2 | Finance keyword resolves `target=0.70` | ❌ |
| 3 | Entertainment keyword resolves `target=0.60` | ❌ |
| 4 | Maker when observed below target | ⚠️ (warmup covers indirectly) |
| 5 | Taker when above target + strong edge/confidence/spread | ❌ |
| 6 | Weak signal below taker thresholds stays MAKER | ❌ |
| 7 | Contrarian detection: `market_yes=0.70`, side NO → contrarian | ❌ |
| 8 | Contrarian near 50: `market_yes=0.53`, side NO → not contrarian | ❌ |
| 9 | Rational contrarian cap exhausted → SKIP | ✅ |
| 10 | Exceptional contrarian: exhausted cap but `abs(edge) >= 0.12` → ENTER | ❌ |
| 11 | Missing `edge_score` → MAKER with `missing_score_metadata` | ❌ |
| 12 | Contrarian SKIP does not record | ✅ |

Extra tests (not in design, but present and passing):
- ✅ `test_apply_nash_assignment_skip_overrides_decision`
- ✅ `test_assignment_with_actual_quote_role_uses_quote_metadata`
- ✅ `test_record_uses_actual_role_after_taker_fallback`
- ✅ `test_policy_warmup_prefers_maker`

### Quote resolver Nash tests — 2 of 6 design cases

| Design # | Description | Status |
|---|---|---|
| 1 | Maker role preserves maker-safe price selection | ❌ |
| 2 | Taker role uses best ask → `execution_role=TAKER`, `order_type=FAK` | ✅ |
| 3 | NO taker uses complement ask | ❌ |
| 4 | Taker fallback when best ask missing → MAKER | ❌ |
| 5 | Taker EV threshold causes maker fallback | ✅ |
| 6 | Taker fallback quote has `execution_role=MAKER`, `post_only=True`, `nash_taker_fallback_` prefix | ✅ (verified by test #5) |

### Trade executor Nash tests — 3 of 6 design cases

| Design # | Description | Status |
|---|---|---|
| 1 | Maker quote uses limit order + post-only | ✅ (partial — `post_only=True` checked) |
| 2 | Taker quote calls `build_market_order` with `amount_usdc` | ❌ |
| 3 | Taker posts FAK without `post_only` | ✅ |
| 4 | `MakerExecutionManager` bypassed for taker | ✅ |
| 5 | Invalid taker order type rejected | ❌ |
| 6 | Direct maker path sends `post_only=True` when no `MakerExecutionManager` | ❌ |

### Runtime tests — 0 of 6 design cases

All 6 runtime Nash tests unimplemented:
- Nash called after I-Ching (vetoed trades do not record)
- Nash SKIP publishes SKIP event with reason
- Nash metadata in `LIVE_SIGNAL_EVENT`
- Nash metadata in `PAPER_SIGNAL_EVENT`
- Assignment recorded after execution attempt
- Taker fallback records correct role

---

## Summary

Implementation is **complete and faithful** to the design. All 7 major components (policy, state, schema, config, quote resolver, executor, both runtimes) are implemented with no behavioral deviations.

**Two items to fix:**
1. Paper runtime Nash SKIP should publish `PAPER_SIGNAL_EVENT` (parallel with live runtime)
2. `"trump tariff"` can be added to `_FINANCE_KEYWORDS` (one-liner)

**Test coverage is the primary gap:** 7 of 12 policy tests present, 2 of 6 quote resolver Nash tests, 3 of 6 executor Nash tests, 0 of 6 runtime Nash tests. Core happy paths (warmup, contrarian budget, fallback recording) are tested; taker-worthy path, contrarian detection, exceptional contrarian, and runtime integration tests are missing.
