# Enrichment Backoff + Execution Cooldown/Circuit Breaker - Design Spec

**Date:** 2026-04-28  
**Status:** Revised, ready to implement  
**Primary scope:** `src/enrichment/enrichment_service.py`, `src/live_trading/runtime.py`

---

## 1. Problem

The current clean-success signal cache prevents repeated Grok/Gemini calls only when
`enrich_only()` returns a clean signal:

- `enrichment_status == "success"`
- `degraded is False`
- `fallback_used is False`
- `penalty_applied <= 0`

Three gaps remain:

| ID | Scenario | Current consequence |
|----|----------|---------------------|
| A | `enrich_only()` raises during gather/extract | Nothing is cached; next cycle calls providers again |
| B | `enrich_only()` returns non-clean signal: error, degraded, fallback, or penalized | Signal cache rejects it; next cycle calls providers again |
| C | Runtime repeatedly attempts a market after execution/quote failure | After signal cache TTL expires, the same market is enriched again |

Important current-code fact: `LiveTradingRuntime` already stops scanning when
`_is_polymarket_geoblocked_error()` sees `"restricted in your region"` or
`"geoblock"`. If geoblock still repeats in production, the likely causes are:

- the error string variant was not detected;
- the process/container was restarted and cold-started state;
- scan was re-enabled by operator/runtime flow.

This design therefore separates geoblock/account-wide failures from per-market
cooldowns instead of treating every execution failure the same way.

---

## 2. Goals

1. Prevent provider spam after recent enrichment exceptions or low-quality
   enrichment outcomes.
2. Prevent repeated enrichment/execution for the same market after classified
   market-level execution failures.
3. Stop live scanning on account-wide/geoblock failures with an explicit circuit
   breaker path.
4. Preserve `_signal_cache` semantics: clean success only.
5. Keep `EnrichmentService` independent of execution logic.
6. Keep all new TTLs configurable and disabled by setting TTL to `0`.
7. Preserve `process()` behavior for SQS/paper worker paths.

---

## 3. Architecture Decisions

| # | Decision | Reason |
|---|----------|--------|
| D1 | Rename the new cache to `_enrichment_backoff`, not `_error_backoff` | It covers exceptions plus non-clean provider-quality outcomes |
| D2 | Store metadata, not only timestamp | Operator/debug output needs reason and retry timing |
| D3 | Backoff hit returns synthetic `EnrichedSignalEvent(enrichment_status="error")` | `DecisionEngine` already SKIPs this contract |
| D4 | Synthetic backoff event carries `missing_sources=["enrichment_backoff"]` and `raw_analysis` | Telegram/runtime can distinguish cooldown from real provider result |
| D5 | Runtime uses an execution failure classifier | Avoids cooling down all `not result.success` cases blindly |
| D6 | Geoblock/account-wide failure opens a scan-stopping circuit, not per-market skip | Geoblock is not market-specific |
| D7 | Per-market execution cooldown happens before `enrich_only()` | Saves Grok/Gemini calls |
| D8 | Use `time.monotonic()` for all in-memory TTLs | Matches existing signal cache behavior |
| D9 | Lazy eviction on lookup | State is small and single-process |

---

## 4. Layer 1 - Enrichment Backoff

### 4.1 Data model

Add a small internal state object.

```python
@dataclass(frozen=True)
class _EnrichmentBackoffState:
    retry_at: float
    reason: str
    detail: str | None = None
```

Store it by market id:

```python
self._enrichment_backoff: dict[str, _EnrichmentBackoffState] = {}
```

### 4.2 Constructor

```python
def __init__(
    self,
    data_gatherer: DataGatherer,
    extractor: SignalExtractor,
    publisher: Any,
    table: Any | None = None,
    event_bus: Any | None = None,
    signal_cache_ttl_sec: float = 300.0,
    enrichment_backoff_ttl_sec: float = 120.0,
):
    ...
    self._enrichment_backoff_ttl = max(float(enrichment_backoff_ttl_sec), 0.0)
    self._enrichment_backoff: dict[str, _EnrichmentBackoffState] = {}
```

### 4.3 `enrich_only()` algorithm

```python
async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
    token = _paper_market_id.set(event.market_id)
    try:
        cached = self._get_cached_signal(event.market_id)
        if cached is not None:
            return cached

        backoff = self._get_enrichment_backoff(event.market_id)
        if backoff is not None:
            return self._make_backoff_error_event(event.market_id, backoff)

        try:
            gathered = await self.data_gatherer.gather(event)
            enriched = await self._build_enriched_event(event=event, gathered=gathered)
        except Exception as exc:
            self._store_enrichment_backoff(
                event.market_id,
                reason="exception",
                detail=f"{type(exc).__name__}: {exc}",
            )
            raise

        self._persist(enriched)
        self._maybe_store_cached_signal(enriched)

        reason = self._non_clean_reason(enriched)
        if reason is not None:
            self._store_enrichment_backoff(
                event.market_id,
                reason=reason,
                detail=self._non_clean_detail(enriched),
            )

        return enriched
    finally:
        _paper_market_id.reset(token)
```

### 4.4 Non-clean reason classification

This is intentionally a provider-quality throttle, not only an exception cache.

```python
def _non_clean_reason(self, enriched: EnrichedSignalEvent) -> str | None:
    if self._is_cacheable_signal(enriched):
        return None
    if enriched.enrichment_status == "error":
        return "error_status"
    if enriched.degraded:
        return "degraded"
    if enriched.fallback_used:
        return "fallback"
    if enriched.penalty_applied > 0:
        return "penalty"
    return "non_clean"

def _non_clean_detail(self, enriched: EnrichedSignalEvent) -> str:
    return (
        f"status={enriched.enrichment_status}; "
        f"degraded={enriched.degraded}; "
        f"fallback_used={enriched.fallback_used}; "
        f"penalty_applied={enriched.penalty_applied}; "
        f"missing_sources={','.join(enriched.missing_sources)}"
    )
```

### 4.5 Backoff helpers

```python
def _get_enrichment_backoff(self, market_id: str) -> _EnrichmentBackoffState | None:
    if self._enrichment_backoff_ttl <= 0:
        return None
    state = self._enrichment_backoff.get(market_id)
    if state is None:
        return None
    if time.monotonic() >= state.retry_at:
        self._enrichment_backoff.pop(market_id, None)
        logger.info("enrich_only.backoff_expired", market_id=market_id, reason=state.reason)
        return None
    return state

def _store_enrichment_backoff(self, market_id: str, *, reason: str, detail: str | None = None) -> None:
    if self._enrichment_backoff_ttl <= 0:
        return
    state = _EnrichmentBackoffState(
        retry_at=time.monotonic() + self._enrichment_backoff_ttl,
        reason=reason,
        detail=detail,
    )
    self._enrichment_backoff[market_id] = state
    logger.info(
        "enrich_only.backoff_stored",
        market_id=market_id,
        ttl_sec=self._enrichment_backoff_ttl,
        reason=reason,
        detail=detail,
    )

def _make_backoff_error_event(self, market_id: str, state: _EnrichmentBackoffState) -> EnrichedSignalEvent:
    retry_after_sec = max(state.retry_at - time.monotonic(), 0.0)
    logger.info(
        "enrich_only.backoff_hit",
        market_id=market_id,
        reason=state.reason,
        retry_after_sec=retry_after_sec,
    )
    return EnrichedSignalEvent(
        market_id=market_id,
        enrichment_status="error",
        enrichment_source=None,
        agreement_ratio=None,
        confidence_score=None,
        predicted_yes_probability=None,
        source_quality=None,
        raw_payload_ref=None,
        raw_analysis=(
            f"enrichment backoff active; reason={state.reason}; "
            f"retry_after_sec={retry_after_sec:.1f}; detail={state.detail or ''}"
        ),
        degraded=True,
        missing_sources=["enrichment_backoff"],
        penalty_applied=0.0,
        fallback_used=True,
    )
```

### 4.6 Behavior matrix

| Scenario | Signal cache | Backoff | Provider call | Result |
|----------|--------------|---------|---------------|--------|
| Clean signal cache hit | HIT | not checked | No | Return cached clean signal |
| Enrichment backoff active | MISS | HIT | No | Return synthetic error event |
| Clean success | MISS | MISS | Yes | Persist and cache signal |
| Provider exception | MISS | MISS | Yes once | Store backoff and re-raise |
| Error status | MISS | MISS | Yes once | Persist result, store backoff, return result |
| Degraded/fallback/penalized success | MISS | MISS | Yes once | Persist result, store backoff, return result |
| Backoff expired | MISS | expired | Yes | Retry normal pipeline |

---

## 5. Layer 2 - Execution Cooldown + Account Circuit

### 5.1 Runtime state

```python
@dataclass(frozen=True)
class _ExecutionCooldownState:
    retry_at: float
    reason: str
    detail: str | None = None

self._execution_cooldown: dict[str, _ExecutionCooldownState] = {}
self._execution_circuit_reason: str | None = None
```

### 5.2 Constructor

```python
def __init__(
    ...,
    execution_market_cooldown_ttl_sec: float = 300.0,
    execution_transient_cooldown_ttl_sec: float = 60.0,
) -> None:
    ...
    self._execution_market_cooldown_ttl = max(float(execution_market_cooldown_ttl_sec), 0.0)
    self._execution_transient_cooldown_ttl = max(float(execution_transient_cooldown_ttl_sec), 0.0)
    self._execution_cooldown: dict[str, _ExecutionCooldownState] = {}
    self._execution_circuit_reason: str | None = None
```

### 5.3 Failure classifier

Do not key cooldown directly off `not result.success`. Classify first.

```python
ExecutionFailureKind = Literal["none", "market", "transient", "account_circuit"]

def _classify_execution_failure(result: ExecutionResultEvent, exc: BaseException | None = None) -> tuple[ExecutionFailureKind, str]:
    message = str(result.error_message or exc or "")
    normalized = message.lower()

    if _is_polymarket_geoblocked_error(message):
        return "account_circuit", "geoblocked"

    if result.order_status and str(result.order_status).upper() == "SKIPPED":
        return "none", "local_skip"

    market_markers = (
        "market missing clobtokenids",
        "gamma market payload is invalid",
        "invalid token",
        "market closed",
        "not accepting orders",
        "orderbook not found",
    )
    if any(marker in normalized for marker in market_markers):
        return "market", "market_unavailable"

    transient_markers = (
        "timeout",
        "temporarily",
        "connection",
        "rate limit",
        "too many requests",
        "maker-safe executable price",
        "best bid missing",
    )
    if any(marker in normalized for marker in transient_markers):
        return "transient", "transient_execution_error"

    return "transient", "unknown_execution_error"
```

### 5.4 `run_cycle()` placement

Check cooldown before enrichment:

```python
for candidate in candidates:
    if self._stop_event.is_set():
        break

    if self._tp_cancelling_market(str(candidate.market_id)):
        logger.info("live.candidate_skipped_tp_cancelling", market_id=candidate.market_id)
        continue

    cooldown = self._get_execution_cooldown(candidate.market_id)
    if cooldown is not None:
        self._publish_execution_cooldown_skip(candidate, profile=profile, cooldown=cooldown)
        continue

    signal = await self._enrichment_service.enrich_only(candidate)
    ...
```

After execution/quote failure:

```python
try:
    quote = await self._quote_resolver.resolve(decision)
    result = await self._trade_executor.execute_enter(decision, quote)
    execution_exc = None
except Exception as exc:
    execution_exc = exc
    logger.warning("live.execution_failed", market_id=candidate.market_id, error=str(exc), ...)
    result = ExecutionResultEvent(
        market_id=candidate.market_id,
        success=False,
        error_message=str(exc),
    )

if not result.success:
    kind, reason = _classify_execution_failure(result, execution_exc)
    if kind == "account_circuit":
        self._open_execution_circuit(reason=reason, detail=result.error_message)
        self._publish_live_signal_event(...)
        self._publish_live_status(engine_state="ERROR", scan_state="STOPPED", grok_status="IDLE", gemini_status="IDLE")
        return
    if kind in {"market", "transient"}:
        self._store_execution_cooldown(candidate.market_id, kind=kind, reason=reason, detail=result.error_message)
```

### 5.5 Cooldown helpers

```python
def _get_execution_cooldown(self, market_id: str) -> _ExecutionCooldownState | None:
    state = self._execution_cooldown.get(str(market_id))
    if state is None:
        return None
    if time.monotonic() >= state.retry_at:
        self._execution_cooldown.pop(str(market_id), None)
        logger.info("live.execution_cooldown_expired", market_id=market_id, reason=state.reason)
        return None
    return state

def _store_execution_cooldown(self, market_id: str, *, kind: str, reason: str, detail: str | None) -> None:
    ttl = (
        self._execution_market_cooldown_ttl
        if kind == "market"
        else self._execution_transient_cooldown_ttl
    )
    if ttl <= 0:
        return
    self._execution_cooldown[str(market_id)] = _ExecutionCooldownState(
        retry_at=time.monotonic() + ttl,
        reason=reason,
        detail=detail,
    )
    logger.info("live.execution_cooldown_stored", market_id=market_id, kind=kind, reason=reason, ttl_sec=ttl)

def _open_execution_circuit(self, *, reason: str, detail: str | None) -> None:
    self._execution_circuit_reason = reason
    self._scan_enabled = False
    logger.error("live.execution_circuit_open", reason=reason, detail=detail)
```

### 5.6 Skip event payload

When a market is skipped due to cooldown, publish a normal live skip event with
`signal=None`. Telegram can ignore SKIP paging, but logs and UI remain observable.

```python
TradeDecisionEvent(
    market_id=candidate.market_id,
    action="SKIP",
    profile=profile.name,
    sizing_mode=_setting_value(settings.sizing_mode),
    reasons=[f"execution cooldown active: {cooldown.reason}"],
)
ExecutionResultEvent(
    market_id=candidate.market_id,
    success=False,
    error_message=f"execution cooldown active: {cooldown.reason}",
)
```

---

## 6. Settings

Add to `src/config.py`:

```python
enrichment_backoff_ttl_sec: float = 120.0
execution_market_cooldown_ttl_sec: float = 300.0
execution_transient_cooldown_ttl_sec: float = 60.0
```

Add matching entries to `.env.example`.

Wire settings into live/headless paths:

- `src/live_trading/headless.py::_build_enrichment_service`
- `src/live_trading/headless.py::main`
- `src/live_trading/runtime.py::_build_default_enrichment_service`
- `src/gui/__main__.py` shared live enrichment service and `LiveTradingRuntime`

SQS/paper `process()` paths do not need behavior changes because backoff is only
checked by `enrich_only()`.

---

## 7. File Map

| File | Required | Change |
|------|----------|--------|
| `src/config.py` | Yes | Add 3 TTL settings |
| `.env.example` | Yes | Document 3 TTL settings |
| `src/enrichment/enrichment_service.py` | Yes | Add enrichment backoff state, helpers, and `enrich_only()` flow |
| `src/live_trading/runtime.py` | Yes | Add execution classifier, cooldown state, account circuit, skip event |
| `src/live_trading/headless.py` | Yes | Pass TTL settings |
| `src/gui/__main__.py` | Yes | Pass enrichment backoff TTL to shared live service and execution cooldown TTLs to `LiveTradingRuntime` |
| `tests/enrichment/test_enrichment_service.py` | Yes | Add enrichment backoff tests |
| `tests/live_trading/test_runtime.py` | Yes | Add execution cooldown/circuit tests |

---

## 8. Testing Strategy

### 8.1 Enrichment backoff tests

| Test | Expected |
|------|----------|
| `test_enrichment_backoff_set_on_exception` | Exception stores state and re-raises first call |
| `test_enrichment_backoff_hit_returns_synthetic_error_event` | Second call returns error event and does not call gather/extract |
| `test_enrichment_backoff_set_on_error_status` | Extraction error result stores reason `error_status` |
| `test_enrichment_backoff_set_on_degraded_success` | Degraded success stores reason `degraded` |
| `test_enrichment_backoff_set_on_fallback_success` | Fallback success stores reason `fallback` |
| `test_enrichment_backoff_set_on_penalized_success` | Penalized success stores reason `penalty` |
| `test_enrichment_backoff_synthetic_event_has_metadata` | Event has `missing_sources=["enrichment_backoff"]`, `degraded=True`, `fallback_used=True`, `raw_analysis` with reason |
| `test_enrichment_backoff_expires_then_retries` | After TTL, gather/extract are called again |
| `test_enrichment_backoff_disabled_when_ttl_zero` | TTL 0 disables state and always calls pipeline |
| `test_signal_cache_precedence_over_backoff` | Clean signal cache hit still returns cache without checking backoff |
| `test_process_path_not_affected_by_enrichment_backoff` | `process()` still calls pipeline each time |

### 8.2 Execution cooldown/circuit tests

| Test | Expected |
|------|----------|
| `test_geoblock_opens_execution_circuit_and_stops_scan` | Geoblock result disables scan and publishes ERROR/STOPPED |
| `test_geoblock_classifier_catches_restricted_region_variants` | Variants containing restricted/geoblock map to account circuit |
| `test_local_skipped_execution_does_not_store_cooldown` | `order_status="SKIPPED"` has kind `none` |
| `test_market_execution_failure_stores_market_cooldown` | Deterministic market error stores cooldown with market TTL |
| `test_transient_execution_failure_stores_transient_cooldown` | Timeout/best-bid-missing stores cooldown with transient TTL |
| `test_execution_cooldown_prevents_enrichment` | Next cycle for same market does not call `enrich_only()` |
| `test_execution_cooldown_publishes_skip_event` | Skip event includes cooldown reason and `signal=None` |
| `test_execution_cooldown_expires_then_retries` | After TTL, market is enriched again |
| `test_execution_cooldown_disabled_when_ttl_zero` | TTL 0 does not store cooldown |
| `test_execution_success_does_not_store_cooldown` | Success leaves cooldown empty |

---

## 9. Operational Behavior

| Failure | Action | Provider calls in next cycle |
|---------|--------|------------------------------|
| Enrichment exception | Store enrichment backoff, re-raise once | No, until backoff expires |
| Enrichment error/degraded/fallback/penalty | Return current result, store enrichment backoff | No, until backoff expires |
| Execution local skip | Publish current result only | Yes next cycle |
| Execution market-level hard fail | Store per-market cooldown | No for that market until TTL expires |
| Execution transient fail | Store shorter per-market cooldown | No for that market until TTL expires |
| Geoblock/account-wide fail | Open circuit and stop scan | No while scan is stopped |

---

## 10. Non-Goals

- No persistence across process/container restart.
- No Redis/distributed state.
- No changes to `_signal_cache` clean-success semantics.
- No changes to SQS `process()` semantics.
- No exponential backoff in this iteration.

---

## 11. Implementation Order

1. Add config fields and `.env.example` entries.
2. Implement `_EnrichmentBackoffState` and `EnrichmentService` helpers.
3. Update `enrich_only()` and add enrichment tests.
4. Implement runtime execution classifier with focused unit tests.
5. Add runtime cooldown/circuit state and helpers.
6. Update `run_cycle()` and add runtime integration tests.
7. Wire settings in headless/default live/GUI live service creation.
8. Run:

```bash
pytest tests/enrichment/test_enrichment_service.py tests/live_trading/test_runtime.py -v
```
