# Paper Trading — Bug Report

**Date**: 2026-03-27
**Reviewer**: Claude Code Review
**Fixed**: 2026-03-27
**Status**: ✅ All Bugs Fixed

---

## Summary

| Severity | Count |
|----------|-------|
| 🔴 Critical | 2 |
| 🟡 Medium | 3 |
| 🟢 Low | 2 |
| **Total** | **7** |

---

## 🔴 Critical Bugs

### BUG-001 — Race condition: bankroll deducted before position saved

**File**: `src/paper_trading/executor.py`
**Lines**: 72–73

**Description**:
`deduct_stake()` is called before `save_position()`. If the DynamoDB write at line 73 throws an exception (timeout, throttle, network error), the session bankroll has already been deducted but no position record was created. The stake amount disappears from the bankroll permanently with no corresponding open position.

**Current code** (broken):
```python
self._session_manager.deduct_stake(decision.stake_usdc)  # line 72 — runs first
self._repository.save_position(position)                  # line 73 — if this fails, bankroll is gone
```

**Expected code** (correct):
```python
self._repository.save_position(position)                  # save first — if this fails, bankroll untouched
self._session_manager.deduct_stake(decision.stake_usdc)  # deduct only after position is persisted
```

**Impact**: Bankroll inconsistency. Available USDC decreases with no matching open position. Session metrics become wrong.

**Reproduction**: Trigger a DynamoDB `ProvisionedThroughputExceededException` or network timeout during `save_position()`.

---

### BUG-002 — `get_position()` uses `scan(Limit=1)` incorrectly — almost never finds the item

**File**: `src/paper_trading/repository.py`
**Lines**: 58–65

**Description**:
`DynamoDB scan` with `Limit=1` means "examine at most 1 item from storage before stopping", **not** "return at most 1 matching result". With this limit, the scan reads exactly one item from the table (the first item in internal storage order), evaluates the `FilterExpression` against only that one item, and stops. The probability of finding the target item is approximately `1 / total_item_count`.

**Current code** (broken):
```python
def get_position(self, position_id: str) -> PaperPosition | None:
    response = self._positions.scan(
        FilterExpression=Attr("position_id").eq(position_id),
        Limit=1,  # ❌ WRONG — limits items examined, not items returned
    )
    items = response.get("Items", [])
    if not items:
        return None
    return self._deserialize_position(items[0])
```

**Expected code** (correct):
```python
def get_position(self, position_id: str) -> PaperPosition | None:
    response = self._positions.scan(
        FilterExpression=Attr("position_id").eq(position_id),
        # Remove Limit=1 entirely
    )
    items = response.get("Items", [])
    if not items:
        return None
    return self._deserialize_position(items[0])
```

**Note**: Long-term fix is to store `position_id` in the sk or use a dedicated GSI on `position_id` to avoid a full table scan.

**Impact**: `get_position()` silently returns `None` for valid position IDs almost every time it is called. Any caller that depends on fetching a specific position by ID will fail silently.

---

## 🟡 Medium Issues

### BUG-003 — Duplicate price snapshots written per market per resolver cycle

**File**: `src/paper_trading/resolver.py`
**Lines**: 99–123 (`_update_snapshots`)

**Description**:
The snapshot loop iterates over `positions` (one entry per open position), not over unique market IDs. If multiple open positions share the same `market_id` (e.g., two positions on the same market — one YES, one NO), an identical `PaperPriceSnapshot` record is written to DynamoDB for each position. Since the snapshot `sk` is `SNAP#{timestamp}`, all duplicates share the same key and overwrite each other, resulting in redundant DynamoDB `put_item` calls.

**Current code** (inefficient):
```python
for position in positions:                     # iterates per position
    market = markets.get(position.market_id)
    ...
    self._repository.save_price_snapshot(snapshot)  # called N times for same market
```

**Expected code** (efficient):
```python
seen_market_ids: set[str] = set()
for position in positions:
    if position.market_id in seen_market_ids:
        continue
    seen_market_ids.add(position.market_id)
    market = markets.get(position.market_id)
    ...
    self._repository.save_price_snapshot(snapshot)  # called once per market
```

**Impact**: Unnecessary DynamoDB write units consumed. At high position counts (50+ positions on same market), this can cause throttling. No data corruption — duplicates overwrite with identical data.

---

### BUG-004 — `update_metrics()` performs full DynamoDB scan on every position close

**File**: `src/paper_trading/session.py`
**Lines**: 101–115 (`update_metrics`)

**Description**:
`update_metrics()` calls `self._repository.list_closed_positions(session_id=...)` on every invocation in order to recalculate `profit_factor`. This triggers a full `scan` of the `paper_positions` table filtered by state and session_id. As the number of closed positions grows, this operation becomes progressively slower and more expensive in DynamoDB read units.

**Current code** (expensive):
```python
def update_metrics(self, session: PaperSession | None = None) -> PaperSession:
    closed_positions = self._repository.list_closed_positions(session_id=current.session_id)
    wins = [p.pnl_realized or 0.0 for p in closed_positions if (p.pnl_realized or 0.0) > 0]
    losses = [p.pnl_realized or 0.0 for p in closed_positions if (p.pnl_realized or 0.0) < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    current.profit_factor = gross_profit / gross_loss if gross_loss > 0 else ...
```

**Suggested fix**: Add `gross_profit: float = 0.0` and `gross_loss: float = 0.0` fields to `PaperSession`. Update these incrementally in `record_resolution()` instead of recalculating from a scan.

```python
# In record_resolution(), after computing pnl_realized:
if pnl_realized > 0:
    session.gross_profit += pnl_realized
else:
    session.gross_loss += abs(pnl_realized)
session.profit_factor = session.gross_profit / session.gross_loss if session.gross_loss > 0 else session.gross_profit
```

**Impact**: Increasing latency and DynamoDB cost as session grows. After 500+ trades, each resolution triggers a scan reading hundreds of items.

---

### BUG-005 — DynamoDB calls executed on the GUI (main) thread in `_render_closed_positions()`

**File**: `src/gui/panels/paper.py`
**Lines**: 178–196 (`_render_closed_positions`)

**Description**:
`_render_closed_positions()` calls `self._repository.get_active_session()` and `self._repository.list_closed_positions()` directly on the GUI thread. DearPyGUI requires that all rendering happen on the main thread, but I/O blocking calls on this thread will freeze the entire UI until they return. This method is also called from `_on_paper_data_updated()`, which fires every time a `PAPER_DATA_UPDATED` event is published.

**Current code** (blocks GUI thread):
```python
def _render_closed_positions(self) -> None:
    session = self._repository.get_active_session()          # DynamoDB I/O on GUI thread
    closed = self._repository.list_closed_positions(...)     # DynamoDB I/O on GUI thread
```

**Suggested fix**: Cache closed positions in an instance variable. Only refresh the cache when a `PAPER_RESOLVED` event is received (positions actually changed), not on every `PAPER_DATA_UPDATED` event.

```python
# In __init__:
self._cached_closed_positions: list[dict] = []

# In _on_paper_resolved:
self._cached_closed_positions = [p.model_dump() for p in self._repository.list_closed_positions(...)]
self._refresh_from_repository()

# In _render_closed_positions:
# use self._cached_closed_positions instead of querying DynamoDB
```

**Impact**: GUI freeze during DynamoDB calls. Worsens as the number of closed positions grows. In the worst case (slow DynamoDB, many positions), the UI can be unresponsive for several seconds per update cycle.

---

## 🟢 Low Priority Issues

### BUG-006 — "New Session" button has no confirmation dialog

**File**: `src/gui/panels/paper.py`
**Lines**: 198–206 (`_on_new_session`)

**Description**:
Clicking "New Session" immediately archives the current paper session and starts a new one with a fresh bankroll, with no confirmation prompt. A misclick permanently archives the active session and resets the bankroll. The old session data is preserved in DynamoDB but is no longer visible in the active GUI view, and requires manual database lookup to recover.

**Suggested fix**: Add a DearPyGUI confirmation popup before executing session reset.

```python
def _on_new_session(self, *_args) -> None:
    with dpg.window(label="Confirm", modal=True, tag="paper_confirm_modal"):
        dpg.add_text("Archive current session and start a new one?")
        with dpg.group(horizontal=True):
            dpg.add_button(label="Confirm", callback=self._do_create_new_session)
            dpg.add_button(label="Cancel", callback=lambda: dpg.delete_item("paper_confirm_modal"))
```

**Impact**: Accidental data loss (session reset without intent). Low probability but irreversible without direct DynamoDB access.

---

### BUG-007 — `_compute_age()` does not display hours for multi-day positions

**File**: `src/gui/panels/paper.py`
**Lines**: 288–302 (`_compute_age`)

**Description**:
For positions older than 24 hours, the age display collapses to days only (e.g., `"2d"`) instead of days and hours (e.g., `"2d 4h"`) as specified in the design document. This reduces precision in the Open Positions table.

**Current code** (imprecise):
```python
hours = minutes // 60
if hours < 24:
    return f"{hours}h"
return f"{hours // 24}d"  # ❌ drops remaining hours
```

**Expected code** (matches design):
```python
hours = minutes // 60
if hours < 24:
    return f"{hours}h"
days, remaining_hours = divmod(hours, 24)
return f"{days}d {remaining_hours}h"
```

**Impact**: Minor UX inconsistency. No functional impact.

---

## Verification Checklist

Before marking bugs as fixed, verify:

- [x] **BUG-001**: Swap order in `executor.py` — position saved before bankroll deducted
- [x] **BUG-002**: Remove `Limit=1` from `repository.py get_position()`
- [x] **BUG-003**: Add `seen_market_ids` deduplication set in `resolver.py _update_snapshots()`
- [x] **BUG-004**: Add `gross_profit`/`gross_loss` fields to `PaperSession`, update incrementally in `record_resolution()`
- [x] **BUG-005**: Cache closed positions in `PaperPanel`, avoid DynamoDB calls on GUI thread
- [x] **BUG-006**: Add modal confirmation to `_on_new_session()`
- [x] **BUG-007**: Fix `_compute_age()` to display `"{days}d {hours}h"` format

---

*Generated from code review of paper trading implementation on 2026-03-27.*  
*All 7 bugs verified and fixed on 2026-03-27.*
