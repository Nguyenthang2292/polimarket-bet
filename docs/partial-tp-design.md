# Partial Take Profit — Design Document

**Status:** Approved  
**Date:** 2026-05-04  
**Scope:** `src/execution/`, `src/live_trading/telegram_bridge.py`, `control_config.yaml`

---

## 1. Context & Problem

### Current behaviour
- `PositionTakeProfitService` scans wallet positions every cycle.
- When `pnl_pct >= target_pct` (single global threshold), it closes **100% of the position** at once.
- `TP_POSITION_CLOSE_RESULT` events are published to the event bus but **TelegramBridge does not subscribe** to any TP events → zero notifications after a TP execution.

### Goal
1. **Partial TP with fixed tiers** — close a fraction of the position at each profit milestone.
2. **Trailing stop on the final tier** — follow the price peak, sell when it pulls back by X%, but never below a floor.
3. **Telegram notification** after every partial close — market, fill details, remaining position, next tier, session P&L since midnight UTC.
4. **Hot-reloadable config** via `control_config.yaml`, with code defaults as fallback.

---

## 2. Understanding Summary

| Item | Decision |
|------|----------|
| Tier type | Fixed tiers + trailing stop on last tier |
| Config location | `control_config.yaml` (hot-reload), code defaults as fallback |
| Trailing stop | Peak-based with floor protection |
| Notification content | Per-close: full details + session P&L since midnight UTC |
| State persistence | In-memory only — restart resets tier progress (acceptable) |
| `close_pct` basis | % of **original qty** at entry |

---

## 3. Decision Log

| # | Decision | Alternatives considered | Rationale |
|---|----------|------------------------|-----------|
| 1 | Approach 1: extend with `PartialTpTiersMixin` | New coordinator layer; modify rows_mixin directly | Follows existing mixin pattern; isolates tier logic; testable independently |
| 2 | `close_pct` on original qty | Remaining qty | More predictable for operator; easier to reason about total exposure |
| 3 | Trailing only on last tier | Trailing on all tiers | Simplicity; earlier tiers are fixed profit locks |
| 4 | Config in `control_config.yaml` | `.env`; Telegram commands | Already has hot-reload; consistent with existing `tp_pos_*` pattern |
| 5 | Session P&L since midnight UTC | Since bot start | More meaningful daily metric; aligns with trading day |
| 6 | Add `override_qty` to `close_position` | Create synthetic WalletPosition | Less invasive; executor logic unchanged |
| 7 | Fresh state on restart | DynamoDB persistence | Low risk (tiers start over); avoids infra complexity |

---

## 4. Config Schema

Add to `control_config.yaml`:

```yaml
# Partial take-profit tiers.
# Tiers are evaluated in order. Each tier fires once per position entry.
# close_pct is % of ORIGINAL qty at entry (not remaining).
#
# The last entry must be a trailing block (not an at_pct tier).
# If this section is absent, the service falls back to the legacy
# single-threshold behaviour controlled by tp_pos_target_pct.

tp_tiers:
  - at_pct: 15        # trigger when pnl >= 15%
    close_pct: 30     # close 30% of original qty

  - at_pct: 30        # trigger when pnl >= 30%
    close_pct: 50     # close 50% of original qty

  - trailing:
      pullback_pct: 10   # sell when price drops 10% from peak pnl
      floor_pct: 40      # never sell if pnl would be below 40%
```

### Code defaults (used when `tp_tiers` key is absent)

```python
DEFAULT_TP_TIERS = [
    {"at_pct": 15.0, "close_pct": 30.0},
    {"at_pct": 30.0, "close_pct": 50.0},
    {"trailing": {"pullback_pct": 10.0, "floor_pct": 40.0}},
]
```

When `tp_tiers` is absent AND `tp_pos_target_pct` is set, the legacy single-threshold path remains active (backward compatible).

---

## 5. Data Model Changes

### 5a. `TokenRuntime` — add fields

File: `src/execution/position_take_profit/models.py`

```python
@dataclass(slots=True)
class TokenRuntime:
    # --- existing fields unchanged ---
    token_id: str
    state: str = "IDLE"
    # ... (all current fields) ...

    # --- new fields for partial TP ---
    original_qty: float = 0.0          # qty at first detection this entry
    tier_index: int = 0                # which tier is next to execute (0-based)
    tiers_done: int = 0                # how many tiers have completed
    peak_pnl_pct: float | None = None  # highest pnl_pct seen while in trailing mode
    trailing_active: bool = False       # True when final trailing tier is being watched
```

### 5b. `TierConfig` — new dataclass

File: `src/execution/position_take_profit/models.py`

```python
@dataclass(frozen=True)
class FixedTierConfig:
    at_pct: float      # pnl threshold to trigger
    close_pct: float   # % of original qty to close

@dataclass(frozen=True)
class TrailingTierConfig:
    pullback_pct: float   # % drop from peak pnl that triggers close
    floor_pct: float      # minimum pnl_pct — never sell below this

TierConfig = FixedTierConfig | TrailingTierConfig
```

---

## 6. New Component: `PartialTpTiersMixin`

File: `src/execution/position_take_profit/tiers_mixin.py`

### Responsibilities
- Parse and validate `tp_tiers` from `control_config.yaml` payload.
- Determine per-token: which tier is next, what qty to close, whether to trigger.
- Track peak pnl for trailing stop.
- Expose `_get_close_qty(token_id, current_pnl_pct, current_qty) -> float | None`.

### Core logic

```
_get_close_qty(token_id, pnl_pct, net_qty):
    runtime = self._token_runtime[token_id]
    tiers = self._parsed_tiers   # list[TierConfig]

    if runtime.tier_index >= len(tiers):
        return None   # all tiers exhausted

    current_tier = tiers[runtime.tier_index]

    if isinstance(current_tier, FixedTierConfig):
        if pnl_pct < current_tier.at_pct:
            return None                          # not yet
        qty = runtime.original_qty * (current_tier.close_pct / 100.0)
        return max(qty, 0.0)

    if isinstance(current_tier, TrailingTierConfig):
        runtime.trailing_active = True
        if runtime.peak_pnl_pct is None or pnl_pct > runtime.peak_pnl_pct:
            runtime.peak_pnl_pct = pnl_pct       # update peak

        pullback_triggered = pnl_pct <= runtime.peak_pnl_pct - current_tier.pullback_pct
        above_floor = pnl_pct >= current_tier.floor_pct

        if pullback_triggered and above_floor:
            return max(net_qty, 0.0)             # close all remaining
        if not above_floor and pnl_pct < current_tier.floor_pct:
            # price dropped below floor — hold, do not sell
            return None
        return None
```

### Tier advancement

Called in `_handle_execution_outcome` after a successful partial close:

```
runtime.tier_index += 1
runtime.tiers_done += 1
runtime.state = "IDLE"          # ready to watch next tier
```

### Config parsing

```python
def _load_tiers_from_payload(self, payload: dict) -> list[TierConfig]:
    raw = payload.get("tp_tiers")
    if not isinstance(raw, list) or not raw:
        return self._default_tiers()
    tiers = []
    for item in raw:
        if "trailing" in item:
            t = item["trailing"]
            tiers.append(TrailingTierConfig(
                pullback_pct=float(t.get("pullback_pct", 10.0)),
                floor_pct=float(t.get("floor_pct", 40.0)),
            ))
        else:
            tiers.append(FixedTierConfig(
                at_pct=float(item["at_pct"]),
                close_pct=float(item["close_pct"]),
            ))
    return tiers
```

Validation rules (raise `ValueError` on failure):
- At least 2 entries.
- All `FixedTierConfig` entries must appear before any `TrailingTierConfig`.
- Exactly one `TrailingTierConfig` allowed, must be last.
- `at_pct` values must be strictly increasing.
- `close_pct` values: sum across fixed tiers must be ≤ 100%.
- `pullback_pct` > 0, `floor_pct` >= 0.

---

## 7. Changes to `PositionTakeProfitService`

File: `src/execution/position_take_profit_service.py`

### 7a. Inherit `PartialTpTiersMixin`

```python
class PositionTakeProfitService(
    PositionTakeProfitRowsMixin,
    PositionTakeProfitMetricsMixin,
    PositionTakeProfitEventsMixin,
    PartialTpTiersMixin,          # ← new
):
```

### 7b. `_build_row` — use tier threshold instead of global threshold

```python
# Before (rows_mixin.py):
if pnl_pct >= effective_threshold_pct:
    will_trigger = "YES"

# After — tier-aware:
close_qty = self._get_close_qty(token_id, pnl_pct, position.net_qty)
if close_qty is not None and close_qty > DUST_QTY:
    will_trigger = "YES"
    row["partial_close_qty"] = close_qty
    row["tier_index"] = runtime.tier_index
```

### 7c. `original_qty` capture

When `tier_index == 0` and we first detect a position, set:

```python
if runtime.original_qty == 0.0:
    runtime.original_qty = float(position.net_qty)
```

### 7d. `apply_config` — reload tiers

```python
def apply_config(self, payload=None, **kwargs):
    # ... existing config ...
    if isinstance(payload, dict) and "tp_tiers" in payload:
        try:
            self._parsed_tiers = self._load_tiers_from_payload(payload)
        except ValueError as exc:
            logger.warning("tp_position.invalid_tiers_config", error=str(exc))
```

### 7e. `_handle_execution_outcome` — advance tier on success

```python
if result.success:
    runtime.tier_index += 1
    runtime.tiers_done += 1
    runtime.peak_pnl_pct = None if not runtime.trailing_active else runtime.peak_pnl_pct
    runtime.trailing_active = (runtime.tier_index == len(self._parsed_tiers) - 1
                                and isinstance(self._parsed_tiers[-1], TrailingTierConfig))
    runtime.state = "IDLE"   # watch for next tier
    return
```

---

## 8. Changes to `MarketCloseExecutor`

File: `src/execution/market_close_executor.py`

Add `override_qty` optional parameter to `close_position`:

```python
async def close_position(
    self,
    position: WalletPosition,
    *,
    idempotency_key: str | None = None,
    stale_quote_used: bool = False,
    override_qty: float | None = None,   # ← new
) -> PositionCloseResult:
    qty = float(override_qty) if override_qty is not None else float(position.net_qty or 0.0)
    # rest unchanged
```

`_execute_close` in `PositionTakeProfitService` passes `partial_close_qty` from the row:

```python
return await executor.close_position(
    position,
    idempotency_key=idempotency_key,
    stale_quote_used=stale_quote_used,
    override_qty=row.get("partial_close_qty"),   # None = full close (legacy)
)
```

---

## 9. Changes to `TelegramBridge`

File: `src/live_trading/telegram_bridge.py`

### 9a. Subscribe to TP events in `attach()`

```python
def attach(self, bus: AppEventBus) -> None:
    bus.subscribe("LIVE_SIGNAL_EVENT", self.safe_on_signal)
    bus.subscribe("LIVE_STATUS", self.safe_on_status)
    bus.subscribe("TP_POSITION_CLOSE_RESULT", self.safe_on_tp_close)   # ← new
    self._attached = True
```

### 9b. Session P&L accumulator

```python
# In __init__:
self._session_pnl_usdc: float = 0.0
self._session_pnl_reset_day: int = -1   # UTC day number

def _get_session_pnl(self) -> float:
    today = time.gmtime().tm_yday
    with self._lock:
        if today != self._session_pnl_reset_day:
            self._session_pnl_usdc = 0.0
            self._session_pnl_reset_day = today
        return self._session_pnl_usdc

def _add_tp_pnl(self, realized_pnl: float) -> float:
    today = time.gmtime().tm_yday
    with self._lock:
        if today != self._session_pnl_reset_day:
            self._session_pnl_usdc = 0.0
            self._session_pnl_reset_day = today
        self._session_pnl_usdc += realized_pnl
        return self._session_pnl_usdc
```

### 9c. TP close handler

```python
def safe_on_tp_close(self, payload: dict | None) -> None:
    try:
        self._on_tp_close(payload)
    except Exception:
        logging.getLogger(__name__).exception("headless.telegram_bridge_tp_close_handler_failed")

def _on_tp_close(self, payload: dict | None) -> None:
    if not isinstance(payload, Mapping):
        return
    if not bool(payload.get("success")):
        return   # failures handled separately via DEGRADED alert

    fill_price = self._as_float(payload.get("fill_price"))
    fill_size  = self._as_float(payload.get("fill_size"))
    cost_usdc  = self._as_float(payload.get("cost_usdc"))     # partial cost basis
    realized   = fill_price * fill_size - cost_usdc
    session_pnl = self._add_tp_pnl(realized)

    text = self._format_tp_close(payload, realized_pnl=realized, session_pnl=session_pnl)
    self._notifier.send_async(text, level="trade")
```

### 9d. Notification format

```
💰 [PARTIAL TP] Will Trump win 2024?
Tier: 1/3 | Outcome: YES
Closed: 30% (12.5 shares) @ $0.72
Realized: +$4.20 (+18.5%)
Remaining: ~70% position
Next tier: +30% profit
📊 Session P&L today: +$11.40
```

Fields sourced from `TP_POSITION_CLOSE_RESULT` event payload (already emitted):
- `market` / `outcome` / `fill_price` / `fill_size` / `tier_index` / `tiers_done`

Additional fields to add to `_publish_close_result` event:
- `tier_index` — which tier just executed
- `total_tiers` — total tier count
- `partial_close_pct` — % of original qty just closed
- `remaining_qty` — qty still open after this close
- `next_tier_at_pct` — next tier threshold (or `"trailing"`)
- `cost_usdc` — partial cost basis for realized P&L calc

---

## 10. Event Flow (Sequence)

```
scan cycle
  └─ _build_row(position)
       └─ _get_close_qty(token_id, pnl_pct, net_qty)   [PartialTpTiersMixin]
            ├─ FixedTier: pnl >= at_pct → qty = original_qty * close_pct/100
            └─ TrailingTier: update peak, check pullback+floor
  └─ row["will_trigger"] = "YES", row["partial_close_qty"] = qty
  └─ _enqueue_trigger(position, row)
       └─ ExecutionRequest → _execution_queue

worker thread
  └─ _execute_close(position, override_qty=partial_close_qty)
       └─ MarketCloseExecutor.close_position(override_qty=...)
       └─ PositionCloseResult → _execution_results

drain outcomes
  └─ _handle_execution_outcome()
       ├─ success=True → runtime.tier_index += 1, state="IDLE"
       └─ _publish_close_result(... tier_index, remaining_qty ...)

TelegramBridge
  └─ safe_on_tp_close(payload)
       └─ _format_tp_close() → notifier.send_async()
```

---

## 11. Backward Compatibility

| Scenario | Behaviour |
|----------|-----------|
| `tp_tiers` absent from yaml | Falls back to single `tp_pos_target_pct` threshold (full close) |
| `override_qty=None` in `close_position` | Uses `position.net_qty` — identical to current behaviour |
| Bot restart mid-tier | `tier_index` resets to 0; position re-scanned fresh; tiers already executed won't re-fire because the qty was already sold |

---

## 12. Files to Create / Modify

| File | Change |
|------|--------|
| `src/execution/position_take_profit/models.py` | Add `FixedTierConfig`, `TrailingTierConfig`, extend `TokenRuntime` |
| `src/execution/position_take_profit/tiers_mixin.py` | **New file** — `PartialTpTiersMixin` |
| `src/execution/position_take_profit/rows_mixin.py` | Use `_get_close_qty()`, store `partial_close_qty` in row |
| `src/execution/position_take_profit/events_mixin.py` | Add `tier_index`, `total_tiers`, `remaining_qty`, `next_tier_at_pct`, `cost_usdc` to `_publish_close_result` |
| `src/execution/position_take_profit_service.py` | Inherit `PartialTpTiersMixin`, advance tier on success, capture `original_qty` |
| `src/execution/market_close_executor.py` | Add `override_qty` param to `close_position` |
| `src/live_trading/telegram_bridge.py` | Subscribe `TP_POSITION_CLOSE_RESULT`, add session P&L accumulator, add `_on_tp_close` + `_format_tp_close` |
| `control_config.yaml` | Add `tp_tiers` section |

---

## 13. Testing Strategy

| Test | File |
|------|------|
| `PartialTpTiersMixin` — config parsing, validation errors | `tests/execution/test_partial_tp_tiers_mixin.py` |
| `PartialTpTiersMixin` — fixed tier trigger/no-trigger at boundary | same |
| `PartialTpTiersMixin` — trailing: peak tracking, pullback trigger, floor protection | same |
| `PartialTpTiersMixin` — tier advancement after success | same |
| `MarketCloseExecutor.close_position` — `override_qty` respected | `tests/execution/test_market_close_executor.py` |
| `TelegramBridge._on_tp_close` — notification format, session P&L accumulation, midnight reset | `tests/live_trading/test_telegram_bridge.py` |
| Integration — full scan cycle produces partial close then advances tier | `tests/execution/test_position_take_profit_service.py` |

---

## 14. Assumptions

1. `MarketCloseExecutor` already handles partial fills gracefully (confirmed — chunked close logic exists).
2. Session P&L is an in-memory approximation; cost basis for partial close is estimated as `fill_size / original_qty * total_cost_usdc`.
3. Tiers are immutable once loaded per-run; config reload replaces `_parsed_tiers` but does not reset in-flight token states.
4. A position whose `net_qty` drops below `DUST_QTY` after a partial close is considered closed — tier tracking resets naturally.
5. `TP_POSITION_CLOSE_RESULT` event already contains sufficient data for Telegram formatting; minor additions listed in §9d.
