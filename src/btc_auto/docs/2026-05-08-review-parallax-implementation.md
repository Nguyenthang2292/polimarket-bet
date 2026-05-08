# Review: Implementation vs Design — Parallax Copy Trading Bot Integration

**Date:** 2026-05-08
**Design doc:** `2026-05-08-design-parallax-copy-trading-bot-integration.md`
**Design review:** `2026-05-08-review-parallax-design.md`
**Reviewer:** Claude (automated code review)
**Test run:** 719 tests pass — zero regressions

---

## Checklist theo Review Issues

| Review Item | File(s) | Status | Ghi chú |
|---|---|---|---|
| **CRIT-1** Double-arb single code path | `candidate_selector.py:480-553` | Fixed | `_check_arb()` upgrades to realtime depth khi `parallax.arb.enabled` — không tạo priority slot riêng |
| **CRIT-2** `combined_ask_stop` → persistent halt | `candidate_selector.py:134,485-486,515-516,765` | Fixed | `_parallax_halted_markets: set[str]` persist suốt window, clear khi window đổi |
| **CRIT-3** Hourly loss circuit breaker | `parallax_models.py:52-101`, `candidate_selector.py:136,498-500,721-752` | Fixed | `ParallaxRollingPnL` + `max_loss_per_hour_usdc` config + `record_realized_pnl()` |
| **MED-4** `ArbOpportunity.max_shares` | `candidate_selector.py:74,529-534`, `executor.py:385-397,536-540` | Fixed | `max_shares: float | None = None`, flows to `_place_single_leg()` |
| **MED-5** `remaining_budget` source | `candidate_selector.py:133,523-528,705-719,765-766` | Fixed | `_parallax_spend_by_market: dict[str, float]` + `record_arb_fills()` + window reset |
| **MED-6** Inventory imbalance `*2` | `__init__.py:399` | Partial | Config field exists (`max_inventory_imbalance_usdc: float = 10.0`) nhưng chưa enforce runtime — xem BUG-3 |
| **MED-7** `ladder_levels: list[float]` | `__init__.py:70-79,401,1076` | Fixed | `_coerce_float_list()` helper + `list[float]` type |
| **MED-8** `cancel_market(condition_id)` | `executor.py:580-589` | Fixed | Graceful fallback: `cancel_market()` nếu CLOB client có, else `cancel_all()` |
| **MED-9** Mirror mode caps | `strategies/copy_trade.py:105-121` | Fixed | Tất cả sizing modes đều đi qua `per_trade_cap`, `market_cap`, `hour_cap`, `total_cap` |
| **MIN-10** `start_after_open_sec = 2` | `window_scheduler.py:14`, `__init__.py:388` | Fixed | Match upstream value |
| **MIN-11** `outcome` normalization | `parallax_activity_feed.py:142-148` | Fixed | String first, fallback `outcomeIndex` 0→YES, 1→NO |
| **MIN-12** HTTP keepalive | `parallax_activity_feed.py:58,107-108` | Fixed | Single `httpx.AsyncClient` instance, reused |
| **MIN-13** `test_parallax_pnl.py` | `tests/btc_auto/test_parallax_pnl.py` | Fixed | Test exists, passes |

---

## Bugs từ djienne review — đã fix

| Bug | File | Status |
|---|---|---|
| BUG-1 AdaptiveOptimizer hardcoded values | `adaptive_optimizer.py:72-100` | Fixed — nhận `current_pair_cost` và `current_window_minutes` params |
| BUG-2 CircuitBreaker._allow() race condition | `resilience.py:66` | Fixed — `async with self._lock` |
| BUG-3 get_snapshot max() over None | `realtime_feed.py:144` | Fixed — filter-then-max |
| BUG-4 OrderValidationError @dataclass(slots=True) | `resilience.py:114-117` | Fixed — plain class + `super().__init__()` |

---

## Bugs cần fix

### BUG-1 — DCA block truy cập `best.decision.strategy` trên `DCAOpportunity` (High)

**File:** `src/gui/panels/btc_auto_parts/btc_auto_runtime_mixin.py:406`

```python
# Hiện tại (sai):
if isinstance(best, DCAOpportunity):
    ...
    position_dict["strategy"] = str(best.decision.strategy)  # AttributeError!
```

`DCAOpportunity` không có attribute `decision`. Dòng này crash với `AttributeError` khi DCA trade được execute. Đây là copy-paste swap với StrategyOpportunity block (xem BUG-2).

```python
# Fix:
    position_dict["strategy"] = "dca"
```

---

### BUG-2 — StrategyOpportunity block hardcode strategy = "dca" (Medium)

**File:** `src/gui/panels/btc_auto_parts/btc_auto_runtime_mixin.py:446`

```python
# Hiện tại (sai):
if isinstance(best, StrategyOpportunity):
    ...
    position_dict["strategy"] = "dca"  # Wrong! Should be decision.strategy
```

Strategy name bị hardcode thành `"dca"` thay vì `str(best.decision.strategy)`. Khi `record_realized_pnl()` được gọi sau settlement, strategy name sai → `ParallaxRollingPnL` track sai strategy → hourly loss circuit breaker (CRIT-3) bị phân tán qua wrong strategy labels.

```python
# Fix:
    position_dict["strategy"] = str(best.decision.strategy)
```

**Relationship:** BUG-1 và BUG-2 là copy-paste swap — line 406 có code thuộc line 446 và ngược lại.

---

### BUG-3 — `max_inventory_imbalance_usdc` config field không enforce (Low)

**File:** `src/btc_auto/__init__.py:399` (defined), `src/btc_auto/candidate_selector.py` (không used)

`ParallaxArbConfig.max_inventory_imbalance_usdc: float = 10.0` tồn tại trong config nhưng không có runtime check nào trong `_check_arb()`. Design doc Section 8.2 nói:

> Transition the market state to HALTED when combined asks exceed combined_ask_stop or inventory imbalance exceeds max_inventory_imbalance_usdc.

`combined_ask_stop` đã được implement (CRIT-2). Nhưng inventory imbalance check bị bỏ sót. Cần thêm:

```python
# Trong _check_arb(), sau parallax snapshot block:
if parallax_arb.enabled:
    market_spend = self._parallax_spend_by_market.get(market_id, 0.0)
    # Compute imbalance from arb fill tracking or DualSideLadderState (Phase 6)
    # For taker mode, approximate from yes/no spend ratio
```

**Priority:** Low — `combined_ask_stop` halt đã cover most dangerous cases. Imbalance check chủ yếu cần khi `mode="ladder"` (Phase 6, hiện disabled).

---

## Test Coverage

| Test File | Tests | Status |
|---|---|---|
| `tests/btc_auto/strategies/test_copy_trade.py` | 2 | Pass |
| `tests/btc_auto/test_parallax_activity_feed.py` | 1 | Pass |
| `tests/btc_auto/test_parallax_pnl.py` | 1 | Pass |
| `tests/btc_auto/test_parallax_integration.py` | 1 | Pass |
| `tests/btc_auto/test_window_scheduler.py` | 2 | Pass |
| **Regression tests** (all btc_auto) | 712 | Pass |
| **Total** | **719** | **All Pass** |

---

## Proposed Files vs Actual

| Proposed | Actual File | Status |
|---|---|---|
| `parallax_models.py` | `src/btc_auto/parallax_models.py` | Done |
| `parallax_activity_feed.py` | `src/btc_auto/parallax_activity_feed.py` | Done |
| `parallax_pnl.py` | `src/btc_auto/parallax_pnl.py` | Done (re-exports from parallax_models) |
| `strategies/copy_trade.py` | `src/btc_auto/strategies/copy_trade.py` | Done |
| `window_scheduler.py` | `src/btc_auto/window_scheduler.py` | Done |
| `settlement.py` | `src/btc_auto/settlement.py` | Done (Protocol + NullService) |
| Config (ParallaxConfig, etc.) | `src/btc_auto/__init__.py` | Done |

---

## What the Implementation Gets Right

| Item | Assessment |
|---|---|
| Single arb code path (CRIT-1 fix) | `_check_arb()` upgrades seamlessly with realtime depth — no second priority slot |
| Persistent per-window halt (CRIT-2 fix) | `_parallax_halted_markets` set clears on window boundary, not per-tick |
| Rolling PnL with hourly window (CRIT-3 fix) | `ParallaxRollingPnL` purges stale events, tracks loss/profit separately |
| `record_arb_fills()` / `record_realized_pnl()` / `record_strategy_fill()` wired in runtime | All three called from `btc_auto_runtime_mixin.py` at correct points |
| Copy trade dry_run default | `dry_run: bool = True` — shadow mode by default |
| All parallax features `enabled: False` by default | Matches design principle |
| Activity feed warmup-then-emit pattern | First `poll_once()` seeds dedup cache, returns `[]` |
| `CopyTradeStrategy` budget commits only after fill | `record_fill()` separate from `evaluate()` |
| `cancel_market()` graceful fallback | Uses CLOB client method if available, else `cancel_all()` |
| Settlement as Protocol with NullService | Correct deferral — Phase 7-8 |
| Window scheduler 5-min alignment | `floor(now/300)*300` slug matching upstream |

---

## Verdict

Implementation phù hợp design review ở tất cả critical issues:
- 3 CRIT issues đều resolved correctly
- 6/7 MED issues resolved (MED-6 imbalance check deferred — acceptable cho Phase 1)
- 4/4 MIN issues resolved
- 4/4 djienne bugs fixed

**2 bugs cần fix** — BUG-1 (High) sẽ crash khi DCA trade execute, BUG-2 (Medium) ghi sai strategy name cho mọi strategy trade. Cả hai là copy-paste swap cùng file.
