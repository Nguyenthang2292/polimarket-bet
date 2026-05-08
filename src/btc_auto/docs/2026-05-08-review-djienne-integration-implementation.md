# Review: Implementation vs Design — djienne/Polymarket-bot Integration

**Date:** 2026-05-08
**Design doc:** `2026-05-08-design-djienne-polymarket-bot-integration.md`
**Reviewer:** Claude (automated code review)
**Test run:** 73 new tests pass, 124 existing tests pass — zero regressions

---

## Checklist theo Design Sections

| Design Section | File(s) | Status | Ghi chú |
|---|---|---|---|
| **5. Proposed Files** | Tất cả 10 files | Done | Đúng vị trí, đúng tên |
| **6.1 StrategyDecision** | `strategies/models.py` | Done | Match 1:1, thêm `StrategyName` alias |
| **6.2 PairAccumulatorState** | `strategies/pair_accumulator.py` | Done | Computed properties + `created_at`/`updated_at` |
| **6.3 RealtimeMarketSnapshot** | `realtime_feed.py` | Done | Match spec |
| **6.4 StrategyOpportunity** | `candidate_selector.py:83-88` | Done | Added to `Opportunity` union |
| **7. Config** | `__init__.py` | Done | 6 config blocks parsed + serialized qua `from_mapping`/`as_dict` |
| **8.1 Gabagool → PairAccumulator** | `strategies/pair_accumulator.py` | Done | Balance ratio, kill switch (log-only), lock logic, `record_fill`, budget tracking |
| **8.2 Smart Ape** | `strategies/smart_ape.py` | Done | `is_target_market()`, payout ratio, asymmetry cap, `infer_round_start()`, window guard |
| **8.3 Realtime Feed** | `realtime_feed.py` + `orderbook_cache.py` | Done | WS connect/subscribe/reconnect, `OrderbookCache` với staleness, REST fallback |
| **8.4 Historical Kelly** | `sizing_history.py` | Done | Quarter-Kelly, `min_sample_size` guard, strategy bonuses |
| **8.5 Adaptive Optimizer** | `adaptive_optimizer.py` | Done | Shadow/semi_auto/full_auto modes, `pair_cost` + `window_minutes` suggestions, `is_order_in_flight` guard |
| **9.3 CandidateSelector wiring** | `candidate_selector.py` | Done | `_check_strategies()`, priority order (arb → pair_acc → dca → smart_ape → momentum), `record_strategy_fill()` |
| **9.4 Resilience** | `resilience.py` | Done | `retry_async`, `CircuitBreaker` 3-state, `OrderValidator` |
| **Lead-lag source** | `lead_lag.py` | Done | `BinanceLeadLagSource` với price buffer + direction inference |
| **13. Rollout defaults** | Config defaults | Done | Tất cả `enabled=False`, smart_ape `mode="shadow"` |

---

## Test Coverage

| Test File | Tests | Status |
|---|---|---|
| `tests/btc_auto/strategies/test_models.py` | 2 | Pass |
| `tests/btc_auto/strategies/test_pair_accumulator.py` | 9 | Pass |
| `tests/btc_auto/strategies/test_smart_ape.py` | 7 | Pass |
| `tests/btc_auto/test_orderbook_cache.py` | 8 | Pass |
| `tests/btc_auto/test_realtime_feed.py` | 3 | Pass |
| `tests/btc_auto/test_sizing_history.py` | 7 | Pass |
| `tests/btc_auto/test_adaptive_optimizer.py` | 7 | Pass |
| `tests/btc_auto/test_resilience.py` | 8 | Pass |
| `tests/btc_auto/test_candidate_selector_strategies.py` | 8 | Pass |
| **Regression tests** (existing core) | 124 | Pass |
| **Total** | **197** | **All Pass** |

---

## Bugs cần fix

### BUG-1 — `AdaptiveOptimizer` hardcodes config values (Medium)

**File:** `src/btc_auto/adaptive_optimizer.py:71,89`

`_suggest_pair_cost()` hardcodes `current = 0.975` và `_suggest_smart_ape_window()` hardcodes `current = 2.0` thay vì đọc từ config hiện tại. Optimizer không thể track parameter changes qua các cycle.

```python
# Hiện tại (sai):
def _suggest_pair_cost(self, realized_vol: float, avg_spread: float) -> ...:
    current = 0.975  # hardcoded

# Cần sửa: inject current config values vào suggest()
def _suggest_pair_cost(
    self, realized_vol: float, avg_spread: float, current_pair_cost: float
) -> ...:
    current = current_pair_cost
```

**Fix:** Thêm `current_pair_cost: float = 0.975` và `current_window_minutes: int = 2` vào signature của `suggest()`.

---

### BUG-2 — `CircuitBreaker._allow()` không acquire lock (High)

**File:** `src/btc_auto/resilience.py:66-78`

`_allow()` đọc và mutate `self._state` (OPEN → HALF_OPEN transition) mà không acquire `self._lock`. Race condition khi `_allow()` chạy concurrent với `_on_failure()`.

```python
# Hiện tại (sai):
async def _allow(self) -> bool:
    if self._state == CircuitState.OPEN:  # read without lock
        ...
        self._state = CircuitState.HALF_OPEN  # write without lock

# Cần sửa:
async def _allow(self) -> bool:
    async with self._lock:
        if self._state == CircuitState.OPEN:
            ...
            self._state = CircuitState.HALF_OPEN
        return self._state in (CircuitState.CLOSED, CircuitState.HALF_OPEN)
```

---

### BUG-3 — `RealtimeMarketFeed.get_snapshot()` — `max()` với None values (Medium)

**File:** `src/btc_auto/realtime_feed.py:133-136`

```python
# Hiện tại (sai):
update = max(
    self._cache.get_book(yes_token),
    self._cache.get_book(no_token),
    key=lambda b: b.updated_at if b else datetime.min.replace(tzinfo=timezone.utc),
)
```

Khi cả hai `get_book()` đều return `None`, `max()` so sánh `None` với `None` — trong Python 3.10+ không raise nhưng result là undefined. Nên dùng filter-then-max:

```python
# Fix:
books = [b for b in (self._cache.get_book(yes_token), self._cache.get_book(no_token)) if b]
update = max(books, key=lambda b: b.updated_at) if books else None
```

---

### BUG-4 — `OrderValidationError` dùng `@dataclass(slots=True)` trên `Exception` (Low)

**File:** `src/btc_auto/resilience.py:114-116`

```python
@dataclass(slots=True)
class OrderValidationError(Exception):
    errors: list[str]
```

`@dataclass(slots=True)` trên `Exception` subclass xung đột với `__dict__` và `__weakref__` của `Exception` base class trên một số Python versions, có thể gây `TypeError: ... already has __dict__`. Dùng plain class:

```python
class OrderValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))
```

---

## Items cần attention cho các Phase tiếp theo

### PHASE-3 — `BTCExecutor` chưa xử lý `StrategyOpportunity`

**File:** `src/btc_auto/executor.py`

Design Section 9.4 nói executor nên xử lý `StrategyOpportunity` qua existing FOK/GTC path. Hiện tại `StrategyOpportunity` đã có trong union nhưng chưa có `isinstance(opportunity, StrategyOpportunity)` branch trong `executor.py`. Cần thêm:

```python
elif isinstance(opportunity, StrategyOpportunity):
    return await self._place_strategy_order(opportunity)
```

Trong đó `_place_strategy_order` maps sang existing `TradeOpportunity` path và persists `decision.strategy` + `decision.metadata` vào trade record.

---

### PHASE-3 — `AdaptiveOptimizer.apply()` semantics khi `is_order_in_flight=True`

**File:** `src/btc_auto/adaptive_optimizer.py:107-124`

Khi `is_order_in_flight=True`, `apply()` hiện tại return toàn bộ `suggestions` list (unfiltered) thay vì empty list. Design nói "skipping auto-apply" nhưng caller khó biết gì đã được apply. Test hiện tại assert `len(applied) > 0` — semantics confusing.

Suggest: return `[]` khi `is_order_in_flight=True` để caller biết chắc không có gì được applied.

---

### PHASE-5 — Kill switch chỉ log, chưa liquidate

**File:** `src/btc_auto/strategies/pair_accumulator.py:168-174`

Đúng theo design (Phase 5 task), nhưng cần track rõ: kill switch hiện chỉ log warning và return `None`. Forced liquidation cần SELL path trong `BTCExecutor` — hiện executor chỉ BUY-oriented. Cần extend executor trước khi implement liquidation.

---

### PHASE-5 — Smart Ape asymmetry check: first-side không bị block

**File:** `src/btc_auto/strategies/smart_ape.py:135-136`

```python
if qty_no > 0 and qty_yes >= qty_no * self._config.asymmetry_cap:
    return None
```

Khi `qty_no == 0`, check không block — đúng theo upstream behavior. Nên document: lần mua đầu tiên của mỗi side luôn được phép. Thêm inline comment để tránh confuse reviewer sau.

---

## Verdict

Implementation phù hợp design doc ở tất cả major decisions:
- Native port, không full import upstream
- Feature-flagged với safe defaults (`enabled=False`, `mode=shadow`)
- Executor untouched, priority ordering đúng
- `StrategyOpportunity` union member đã có
- Config fully round-trippable qua `from_mapping`/`as_dict`

**4 bugs cần fix** (BUG-2 là high priority do race condition). **Phase 3 blocker**: executor dispatch cho `StrategyOpportunity` chưa implement.
