# Live Trading: Grok Alert + Market Time Filter Fix

**Date:** 2026-04-28  
**Scope:** `src/enrichment/grok_client.py`, `src/live_trading/telegram_bridge.py`, `src/ingestion/polymarket_client.py`, `src/live_trading/runtime.py`

---

## Problem 1 – Grok API Out-of-Money Not Reported to Telegram

### Root Cause

When xAI returns HTTP **402 Payment Required** (credits exhausted), the error flows through two silent paths:

**Path A – DualSignalExtractor (headless live bot):**
```
GrokAPIError("Grok API error 402: <body>")
  → _classify_grok_exception()
  → _looks_like_operator_grok_error() checks body for keywords
  → If body lacks keywords → "dual_extractor.grok_failed"   ← NOT in _LOG_EVENT_ALLOW
```

**Path B – DataGatherer fallback:**
```
GrokAPIError("Grok API error 402: <body>")
  → _try_grok_fallback() elif chain
  → _looks_like_grok_operator_error() checks body for keywords
  → If body lacks keywords → "enrichment.grok_fallback_failed"  ← NOT in _LOG_EVENT_ALLOW
```

Even when xAI's body contains keywords ("payment", "credit", etc.) and the `_looks_like_*` check passes → logs `"enrichment.grok_operator_error"` (already in ALLOW list) — Telegram should receive it. However, if xAI's 402 body is generic (e.g. `"Payment Required"` plain text, no JSON), the keywords may not match and the error silently disappears.

### Fix

**`src/enrichment/grok_client.py`** – add explicit 402 branch **before** the generic `>= 400` case:

```python
if status == 402:
    raise GrokAPIError(f"Grok credits exhausted - insufficient credits ({status}): {detail}")
```

Message always contains `"exhausted"`, `"insufficient"`, `"credits"` — all present in `_GROK_OPERATOR_ERROR_MARKERS` — guaranteeing `_looks_like_*` returns `True` regardless of xAI response body.

**`src/live_trading/telegram_bridge.py`** – add safety-net events to `_LOG_EVENT_ALLOW`:

```python
"dual_extractor.grok_failed",      # any unclassified grok error in extractor
"enrichment.grok_fallback_failed", # any unclassified grok error in data gatherer
```

These catch any future Grok errors that don't match the text-based classification.

---

## Problem 2 – Market Selection Window Too Wide (13h+ markets being traded)

### Root Cause

`filter_markets_by_horizon` in `polymarket_client.py` kept markets where:

```
current_time <= game_start_time <= current_time + horizon_hours
```

- `horizon_hours` defaulted to **3** (from `sports_max_horizon_hours`), but markets up to ~13h away were still being returned because the filter referenced `game_start_time`, not actual match kickoff relative proximity.
- Markets that had **already started** were rejected outright (`market_time < current_time` → filtered).

### Desired Logic

| Condition | Keep? |
|-----------|-------|
| Not started, starts within **≤ 1 hour** | ✅ |
| Already started, elapsed ≤ **1/3** of total duration | ✅ |
| Not started, starts in **> 1 hour** | ❌ |
| Already started, elapsed **> 1/3** of duration | ❌ |
| Already resolved (`resolve_time ≤ now`) | ❌ |

### Fix

**`src/ingestion/polymarket_client.py`** – new function `filter_markets_for_live_trading`:

```python
def filter_markets_for_live_trading(
    markets: list[MarketCandidateEvent],
    *,
    start_window_hours: float = 1.0,
    max_elapsed_fraction: float = 1.0 / 3,
    now: datetime | None = None,
) -> tuple[list[MarketCandidateEvent], int]:
```

Logic per market:
1. Reject if `resolve_time <= now` (already over).
2. If `game_start_time is None` → keep only if `resolve_time <= now + start_window_hours`.
3. If `game_start_time > now` → keep only if `game_start_time <= now + start_window_hours`.
4. If `game_start_time <= now` → compute `elapsed_frac = (now - game_start) / (resolve - game_start)`, keep if `elapsed_frac <= max_elapsed_fraction`.

The old `filter_markets_by_horizon` is retained for backward compatibility (used in paper trading / tests).

**`src/live_trading/runtime.py`** – replace the horizon filter call:

```python
# Before
horizon_hours = max(int(getattr(settings, "sports_max_horizon_hours", 3) or 3), 1)
horizon_markets, horizon_filtered = filter_markets_by_horizon(markets, max_horizon_hours=horizon_hours)
logger.info("live.horizon_filter_applied", ...)

# After
start_window_hours = float(getattr(settings, "sports_start_window_hours", 1.0) or 1.0)
max_elapsed_fraction = float(getattr(settings, "sports_max_elapsed_fraction", 1.0 / 3) or 1.0 / 3)
horizon_markets, horizon_filtered = filter_markets_for_live_trading(
    markets,
    start_window_hours=start_window_hours,
    max_elapsed_fraction=max_elapsed_fraction,
)
logger.info("live.time_window_filter_applied", ...)
```

### Config Overrides (optional, via `.env`)

| Variable | Default | Description |
|---|---|---|
| `SPORTS_START_WINDOW_HOURS` | `1.0` | Max hours before kickoff to accept |
| `SPORTS_MAX_ELAPSED_FRACTION` | `0.333` | Max elapsed fraction for in-progress markets |

---

## Files Changed

| File | Change |
|------|--------|
| `src/enrichment/grok_client.py` | Add explicit 402 branch with detectable keywords |
| `src/live_trading/telegram_bridge.py` | Add `"dual_extractor.grok_failed"` and `"enrichment.grok_fallback_failed"` to `_LOG_EVENT_ALLOW` |
| `src/ingestion/polymarket_client.py` | Add `filter_markets_for_live_trading()` function |
| `src/live_trading/runtime.py` | Switch from `filter_markets_by_horizon` to `filter_markets_for_live_trading` |
