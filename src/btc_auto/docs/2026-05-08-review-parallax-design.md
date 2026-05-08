# Review: Design — Parallax Copy Trading Bot Integration

**Date:** 2026-05-08
**Design doc:** `2026-05-08-design-parallax-copy-trading-bot-integration.md`
**Reviewer:** Claude (pre-implementation design review)
**Upstream commit inspected:** `2cabd7f` — `trader.js`, `market.js`, `clob.js`, `config.js`, `activityFeed.js`, `copyTrader.js`, `pnl.js`
**Codebase state:** Zero implementation files exist yet — review is pure design evaluation.

---

## Verdict

The design is **architecturally sound** and correctly defers high-risk components (ladder, settlement). However there are **3 critical issues** that would produce broken or unsafe runtime behavior if implemented as written, plus **6 medium issues** that require spec clarification before coding.

---

## Critical Issues

### CRIT-1 — Double-arb on same market per tick (Priority order conflict)

**Section 9.3** defines priority order:
```
1. Existing immediate arb
2. Parallax top-of-book taker arb  ← NEW
3. Pair accumulator
...
```

Both priority-1 and priority-2 evaluate `yes_price + no_price < threshold` on the same market in the same `select_best_opportunity()` loop. If both yield results, `BTCExecutor` executes two arb orders against the same YES+NO tokens in the same tick.

**Current `_check_arb()`** uses market snapshot prices. **Section 8.2** proposes adding a second depth-based check returning another `ArbOpportunity`. This is not two variants of one check — it is two separate checks that can both fire.

**Fix:** Make these a single code path. When `parallax.arb.enabled`, `_check_arb()` should upgrade to use realtime depth from `RealtimeMarketFeed` rather than adding a second call. The existing `ArbOpportunity` becomes the output of both variants — no new priority slot needed.

---

### CRIT-2 — `COMBINED_ASK_STOP` halt is not a `return None`

**Section 8.2 pseudo-code:**

```python
if combined > config.parallax.arb.combined_ask_stop:
    halt_market()
    return None
```

In upstream `trader.js`:
```javascript
if (combined > COMBINED_ASK_STOP) { this.halted = true; return; }
```

`this.halted = true` is a **persistent per-market circuit breaker** — the bot stops trading that market for the rest of the window, not just the current tick. The design's `halt_market()` placeholder has no implementation spec. If ported as `return None`, it silently skips the current tick and retries next tick — the opposite of the intended halt semantic.

**Fix:** `DualSideLadderState.phase` already has a `"HALTED"` enum value. Specify that `combined > combined_ask_stop` transitions the state to `HALTED` and `_check_arb()` returns `None` early for any market in `HALTED` state for the duration of the window.

---

### CRIT-3 — Hourly loss circuit breaker missing from arb config

Upstream `config.js`:
```
MAX_LOSS_PER_HOUR_USDC: 300
```

This is a **session-level risk control** — the bot stops all trading if realized hourly losses exceed 300 USDC. The design's `ParallaxArbConfig` has no equivalent field. `ParallaxCopyTradeConfig` has `max_usdc_per_hour: float = 50.0` but that is a **spend cap**, not a **loss circuit breaker** — spend caps fire even on profitable trades.

`parallax_pnl.py` is listed in proposed files (Section 5) but has no data contract (no Section 6.x entry) and no corresponding test file in the test table.

**Fix:** Add `max_loss_per_hour_usdc: float = 100.0` to `ParallaxArbConfig`. Add Section 6.5 for `ParallaxPnL` with rolling hourly window struct. Add `test_parallax_pnl.py` to test table.

---

## Medium Issues

### MED-4 — `ArbOpportunity` cannot carry depth-based share sizing

**Section 8.2** pseudo-code computes:
```python
shares = min(snap.top_ask_depth_yes, snap.top_ask_depth_no, ...)
return ArbOpportunity(market=market, yes_price=..., no_price=..., combined_price=...,
                      fee_rate=..., expected_profit_usdc=(1.0 - combined) * shares)
```

`ArbOpportunity` has no `shares` or `size_usdc` field — `BTCExecutor.place_arb_order()` ignores `expected_profit_usdc` and computes its own leg amount via `_compute_arb_leg_amount()` (which uses `config.sizing.fixed_amount_usdc`, not the realtime depth). The depth-based `shares` computed in `_check_arb()` is silently discarded.

**Fix:** One of:
- Add `max_shares: float | None = None` to `ArbOpportunity`; `place_arb_order` uses it when set.
- Return `StrategyOpportunity(strategy="parallax_arb")` with `amount_usdc` pre-computed from depth; `place_strategy_order` handles it.

The design must pick one path and specify it.

---

### MED-5 — `remaining_budget` in Section 8.2 is undefined

The pseudo-code uses `remaining_budget` to cap share sizing:
```python
config.parallax.arb.max_taker_fill_usdc / combined,
remaining_budget / combined,
```

There is no spec for where `remaining_budget` comes from for the **taker arb path**. `DualSideLadderState.total_spent_usdc` tracks spend only when ladder state exists. If `mode="taker"` (no ladder), there is no state object to query.

**Fix:** Specify that the taker arb path maintains a lightweight per-market spend tracker (a `dict[str, float]` keyed by `market_id`, reset each window) or derive it from `max_spend_per_market_usdc - total_spent_from_ladder_state`.

---

### MED-6 — Circuit breaker imbalance threshold uses `* 2` in upstream

Upstream `trader.js`:
```javascript
if (imbalanceUsdc > MAX_INVENTORY_IMBALANCE * 2) this.halted = true;
```

The design has `max_inventory_imbalance_usdc: float = 10.0` and implies the check is `> max_inventory_imbalance_usdc`. The `* 2` multiplier is silently dropped.

With upstream defaults (`MAX_INVENTORY_IMBALANCE = 200`), upstream halts at `> 400 USDC`. The design's default of `10.0` (checked without `*2`) is much tighter — which is intentional for safety, but the deviation from upstream should be explicit.

**Fix:** Document that the design intentionally uses a stricter check (`> max_inventory_imbalance_usdc` without multiplier) and that `10.0` USDC is a conservative default for initial rollout.

---

### MED-7 — `ladder_levels: tuple[float, ...]` does not round-trip through YAML

`ParallaxArbConfig.ladder_levels: tuple[float, ...] = (0.45, 0.48, 0.50, 0.52, 0.55)`

Python `tuple` is not JSON-serializable via `as_dict()` without special handling. `from_mapping()` would receive a `list` from YAML/JSON but construct a dataclass expecting a `tuple`. Every other config field in `BTCAutoConfig` uses `bool/int/float/str/Literal` — this is the only collection.

**Fix:** Change to `ladder_levels: list[float] = field(default_factory=lambda: [0.45, 0.48, 0.50, 0.52, 0.55])` and add `_coerce_float_list()` helper in `from_mapping`.

---

### MED-8 — `place_strategy_order` and `is_order_in_flight` already exist in executor

**Section 9.4** lists as "Allowed changes":
> Reuse `place_strategy_order()` for copy trades  
> Expose `is_order_in_flight` for optimizer/lifecycle guards

Both are **already implemented**:
- `BTCExecutor.place_strategy_order()` — `executor.py:431`
- `BTCExecutor._is_order_in_flight` — `executor.py:118`, guarded at line 973

The missing item is `cancel_market(condition_id)` — `cancel_all()` exists at line 565 but `cancel_market` does not. Upstream `clob.js` has `cancelMarket(conditionId)`. Without this, `mode="ladder"` cannot be enabled as the design requires (Section 8.3: "If `BTCExecutor` cannot guarantee cancel-by-market, ladder mode must stay disabled").

**Action:** Remove the two "already done" items from Section 9.4 and add `cancel_market(condition_id)` as the actual required executor change for Phase 6.

---

### MED-9 — `mirror` sizing mode has no cap clarification

`ParallaxCopyTradeConfig.size_mode: Literal["fixed", "ratio", "mirror"]` — `mirror` matches the source wallet's exact USDC amount. The design doesn't specify whether `max_usdc_per_trade` applies in mirror mode.

Upstream `copyTrader.js`: mirror mode still goes through the same `_computeSize()` path which feeds into `_checkCaps()`. So caps apply in all modes.

**Fix:** Add one sentence to Section 8.5: "All three sizing modes are subject to `max_usdc_per_trade`, `max_usdc_per_market`, and `max_usdc_per_hour` caps."

---

## Minor Issues

### MIN-10 — `start_after_open_sec: int = 1` vs upstream `ENTRY_DELAY_SECONDS = 2`

Design default: 1 second. Upstream: 2 seconds. Upstream comment notes the exchange needs time to settle market state at window open. Using 1 second may hit markets before they accept orders.

**Fix:** Default to 2 to match upstream proven value.

---

### MIN-11 — `WalletTradeEvent.outcome` normalization from `outcomeIndex` unspecified

Design maps both `outcome` (string) and `outcomeIndex` (int) from the Data API to `outcome: Literal["YES","NO"]`. The Live API check in the design header confirms `outcome` and `outcomeIndex` are both present. But the normalization rule is unspecified.

**Fix:** Specify in Section 6.2: use `outcome` string field directly when present and is `"YES"` or `"NO"`; fall back to `outcomeIndex == 0 → "YES"`, `outcomeIndex == 1 → "NO"`.

---

### MIN-12 — `ActivityFeed` missing HTTP keepalive note

Upstream `activityFeed.js` explicitly uses keep-alive HTTP agents for low-latency polling. The `ParallaxActivityFeed` design uses `httpx.AsyncClient` which supports keepalive by default, but the design doesn't mention it.

**Fix:** Note in Section 8.4: use a single `httpx.AsyncClient` instance per feed (not per-request), which maintains HTTP/1.1 keepalive automatically.

---

### MIN-13 — `test_parallax_pnl.py` not in test table

`parallax_pnl.py` is in Section 5 proposed files but has no entry in the test file table.

**Fix:** Add `tests/btc_auto/test_parallax_pnl.py | rolling window, per-market PnL, hourly loss circuit breaker`.

---

## What the Design Gets Right

| Item | Assessment |
|---|---|
| Non-goals (Section 3) — no Node.js import, no second CLOB client, no web3.prc | Correct and well-reasoned |
| Phase structure — scheduler → feed → copy strategy → taker arb → ladder shadow → ladder active → settlement | Sensible risk-staged order |
| `dry_run: bool = True` default for copy trade | Critical safety default, correct |
| Settlement deferred (Phases 7-8) with Protocol interface first | Right call — web3.py adds significant risk |
| `ParallaxActivityFeed` using HTTP polling, not WebSocket | Correct — upstream explains why market WS can't filter by maker wallet |
| Config all off by default | Matches design principle from djienne integration |
| Copy trade priority between arb and Smart Ape | Reasonable — copy is external signal with explicit caps |
| `StrategyOpportunity` as copy-trade output type | Correct — reuses executor path without new code |
| `DualSideLadderState.phase` enum covering `HALTED` | Correct — needed for CRIT-2 fix |
| `REDEEM_DELAY_AFTER_CLOSE: 320` matching upstream | Correct |
| Upstream dependency audit (Section 14) — no ethers/web3.prc | Correct exclusions |

---

## Pre-Implementation Blocklist

These must be resolved before Phase 1 coding:

| # | Item | Blocking Phase |
|---|---|---|
| CRIT-1 | Specify single arb code path (no double-arb) | Phase 4 |
| CRIT-2 | Define `halt_market()` → `HALTED` phase transition | Phase 4 |
| CRIT-3 | Add hourly loss circuit breaker to arb config + Section 6.5 for PnL | Phase 1 |
| MED-4 | Resolve how depth-based shares flow through `ArbOpportunity` or `StrategyOpportunity` | Phase 4 |
| MED-5 | Define `remaining_budget` source for taker arb path | Phase 4 |
| MED-7 | Change `ladder_levels` to `list[float]` | Phase 1 |
| MIN-13 | Add `test_parallax_pnl.py` to test table | Phase 1 |

Lower-priority items (MED-6, MED-8, MED-9, MIN-10, MIN-11, MIN-12) can be addressed in the relevant phase PRs.
