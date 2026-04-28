# Provider API Circuit Breaker - Design Spec

**Date:** 2026-04-28
**Status:** Ready to implement
**Primary scope:** `src/enrichment/*`, `src/live_trading/telegram_bridge.py`, `src/config.py`

---

## 1. Problem

The current enrichment backoff prevents repeated provider calls only per
`market_id`. That is not enough for expensive provider/account-wide failures:

- Grok quota/spending-limit errors affect the whole account, not one market.
- Gemini quota/auth/resource errors can also affect the whole key or key pool.
- Telegram dedupe currently includes `market_id`, so one account-wide provider
  failure can still page once per market and again after the per-market TTL.
- A 120s enrichment backoff is too short for billing/quota exhaustion and still
  retries expensive APIs repeatedly.

Observed production symptom:

- `dual_extractor.grok_operator_error`
- `Grok rate limit hit: ... monthly spending limit ...`
- repeated about every 2 minutes across different markets.

Root cause:

- the design has per-market enrichment backoff, but no provider-wide circuit for
  Grok/Gemini.

---

## 2. Goals

1. Stop real Grok API calls for 1 hour after account-wide Grok operator errors.
2. Stop real Gemini API calls for 1 hour after account-wide Gemini operator errors.
3. Continue operating in degraded mode when only one provider is unavailable.
4. Return a clear synthetic enrichment error when no expensive LLM provider is
   available.
5. Send one Telegram alert when a provider circuit opens, then suppress repeat
   market-level provider alerts during the circuit TTL.
6. Skip new market enrichment while there are active open orders/positions.
7. Keep per-market enrichment backoff for market/result quality issues.
8. Keep circuit settings configurable and disabled by setting TTL to `0`.
9. Preserve SQS/paper paths unless the same provider circuit is explicitly wired
   into those constructors.

---

## 3. Non-Goals

- No persistent circuit state across container restart in this iteration.
- No automatic provider billing API checks.
- No dynamic cost accounting per token/request.
- No Telegram command to reset circuits in this iteration.
- No changes to Polymarket execution cooldown behavior.

---

## 4. Architecture Decisions

| # | Decision | Reason |
|---|----------|--------|
| D1 | Add provider-wide circuit state keyed by provider name, not market id | Quota/auth/billing errors are account-wide |
| D2 | Default operator circuit TTL is 3600 seconds | User wants conservative 1h retry cadence |
| D3 | Circuit check happens before every Grok/Gemini call | Telegram suppression alone still wastes API calls |
| D4 | Grok and Gemini use the same circuit abstraction | Same behavior, separate provider state |
| D5 | Provider circuit open is logged as a single warning/error event without `market_id` | Telegram dedupe must be global |
| D6 | Circuit-hit skips are info/debug logs, not Telegram error logs | Avoid alert spam while circuit is doing its job |
| D7 | Per-market enrichment backoff remains separate | It handles market-specific degraded/error outcomes |
| D8 | If both Grok and Gemini are unavailable, enrichment returns synthetic error | Avoid paying for APIs and avoid fake confidence |
| D9 | Use `time.monotonic()` for in-memory TTLs | Consistent with signal/enrichment backoff |
| D10 | Runtime gates new enrichment while open orders/active positions exist | The bot should not spend Grok/Gemini budget looking for a new entry while it is already managing an active trade |

---

## 5. Provider Circuit Model

Add a small module, for example:

`src/enrichment/provider_circuit.py`

```python
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

ProviderName = Literal["grok", "gemini"]
CircuitKind = Literal["operator", "transient"]


@dataclass(frozen=True)
class ProviderCircuitState:
    provider: ProviderName
    kind: CircuitKind
    reason: str
    detail: str | None
    opened_at: float
    retry_at: float
    alert_key: str


class ProviderCircuitBreaker:
    def __init__(
        self,
        *,
        operator_ttl_sec: float = 3600.0,
        transient_ttl_sec: float = 0.0,
    ) -> None:
        self._operator_ttl = max(float(operator_ttl_sec), 0.0)
        self._transient_ttl = max(float(transient_ttl_sec), 0.0)
        self._states: dict[ProviderName, ProviderCircuitState] = {}

    def get(self, provider: ProviderName) -> ProviderCircuitState | None:
        state = self._states.get(provider)
        if state is None:
            return None
        if time.monotonic() >= state.retry_at:
            self._states.pop(provider, None)
            return None
        return state

    def is_open(self, provider: ProviderName) -> bool:
        return self.get(provider) is not None

    def open(
        self,
        provider: ProviderName,
        *,
        kind: CircuitKind,
        reason: str,
        detail: str | None = None,
    ) -> ProviderCircuitState | None:
        ttl = self._operator_ttl if kind == "operator" else self._transient_ttl
        if ttl <= 0:
            return None

        now = time.monotonic()
        state = ProviderCircuitState(
            provider=provider,
            kind=kind,
            reason=reason,
            detail=detail,
            opened_at=now,
            retry_at=now + ttl,
            alert_key=f"provider_circuit|{provider}|{kind}|{reason}",
        )
        self._states[provider] = state
        return state

    def retry_after_sec(self, provider: ProviderName) -> float | None:
        state = self.get(provider)
        if state is None:
            return None
        return max(state.retry_at - time.monotonic(), 0.0)


class ProviderCircuitOpenError(Exception):
    def __init__(self, provider: ProviderName, state: ProviderCircuitState) -> None:
        self.provider = provider
        self.state = state
        super().__init__(f"{provider} circuit open: {state.reason}")


class AllProvidersCircuitOpenError(Exception):
    def __init__(self, states: dict[ProviderName, ProviderCircuitState]) -> None:
        self.states = states
        providers = ",".join(sorted(states))
        reasons = ",".join(f"{name}={state.reason}" for name, state in sorted(states.items()))
        super().__init__(f"all provider circuits open: providers={providers}; reasons={reasons}")
```

Implementation note:

- `open()` overwrites the existing state for that provider.
- Circuit hits should not extend TTL. Only a new real provider error should open
  or refresh the circuit.
- `ProviderCircuitOpenError` is used inside provider-specific call sites to
  short-circuit one provider without logging a warning/error.
- `AllProvidersCircuitOpenError` is optional for call sites that need an
  exception contract; `EnrichmentService.enrich_only()` should prefer returning
  the synthetic error event directly during preflight.

---

## 6. Failure Classification

### 6.1 Operator/account-wide markers

Classify these as `kind="operator"` and open the 1h circuit:

```python
_PROVIDER_OPERATOR_MARKERS = (
    "billing",
    "balance",
    "credit",
    "credits",
    "exhausted",
    "insufficient quota",
    "monthly spending limit",
    "payment",
    "quota",
    "resource has been exhausted",
    "spend limit",
    "spending limit",
    "unauthorized",
    "invalid api key",
    "forbidden",
)
```

Status-code mapping:

| HTTP status | Provider | Classification |
|-------------|----------|----------------|
| 401 | Grok/Gemini | operator/auth |
| 402 | Grok/Gemini | operator/billing |
| 403 | Grok/Gemini | operator/auth |
| 429 with quota/billing text | Grok/Gemini | operator/quota |
| 429 generic temporary rate limit | Grok/Gemini | operator by default for cost safety |

Reason strings:

- `auth`
- `billing`
- `quota`
- `rate_limit`
- `resource_exhausted`
- `operator_error`

Add this helper to `src/enrichment/provider_circuit.py`:

```python
def classify_provider_operator_reason(exc: BaseException) -> str:
    status_code = _extract_status_code(exc)
    text = str(exc).lower()

    if status_code in {401, 403} or any(
        marker in text for marker in ("unauthorized", "invalid api key", "forbidden", "permission denied")
    ):
        return "auth"
    if status_code == 402 or any(
        marker in text for marker in ("billing", "payment", "balance", "spend limit", "spending limit")
    ):
        return "billing"
    if any(marker in text for marker in ("resource has been exhausted", "exhausted")):
        return "resource_exhausted"
    if status_code == 429 or "rate limit" in text or "too many requests" in text:
        return "rate_limit"
    if any(marker in text for marker in ("quota", "credit", "credits", "insufficient quota")):
        return "quota"
    return "operator_error"


def is_provider_operator_error(exc: BaseException) -> bool:
    status_code = _extract_status_code(exc)
    if status_code in {401, 402, 403, 429}:
        return True
    text = str(exc).lower()
    return any(marker in text for marker in _PROVIDER_OPERATOR_MARKERS)


def _extract_status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None
```

Classification order matters:

- auth/billing should win over generic quota/rate-limit words;
- `"Some resource has been exhausted"` maps to `resource_exhausted`;
- `"monthly spending limit"` maps to `billing`;
- generic HTTP 429 maps to `rate_limit` and still opens the operator circuit by
  default for cost safety.

### 6.2 Transient errors

Timeouts and 5xx provider errors may use a shorter transient circuit later, but
for this implementation:

- default `PROVIDER_TRANSIENT_CIRCUIT_TTL_SEC=0`
- transient circuit disabled unless explicitly configured

This keeps behavior focused on expensive account-wide failures.

---

## 7. Grok Call Sites

Grok is called in two places today.

### 7.1 `DataGatherer._try_grok_fallback()`

Before any Grok model or chat request:

```python
state = self.provider_circuit.get("grok")
if state is not None:
    logger.info(
        "provider_circuit.hit",
        provider="grok",
        reason=state.reason,
        retry_after_sec=self.provider_circuit.retry_after_sec("grok"),
        call_site="data_gatherer.grok_fallback",
    )
    return None
```

On Grok operator exception:

```python
state = self.provider_circuit.open(
    "grok",
    kind="operator",
    reason=classify_provider_operator_reason(exc),
    detail=str(exc),
)
if state is not None:
    logger.error(
        "provider_circuit.opened",
        provider="grok",
        kind=state.kind,
        reason=state.reason,
        retry_after_sec=state.retry_at - time.monotonic(),
        error=str(exc),
    )
```

Do not also emit per-market `enrichment.grok_operator_error` for operator
errors once the circuit event is emitted. That event should become either:

- removed, or
- downgraded to `logger.info(..., event="provider_circuit.opened_source")` and
  ignored by Telegram.

### 7.2 `DualSignalExtractor._grok_extract()`

Before Grok model/chat/search calls:

```python
state = self.provider_circuit.get("grok")
if state is not None:
    raise ProviderCircuitOpenError(provider="grok", state=state)
```

`DualSignalExtractor.extract()` handles this error as a normal degraded
Gemini-only result:

```python
self.last_metadata = DegradeMetadata(
    degraded=True,
    missing_sources=("grok_operator_circuit",),
    penalty_applied=GROK_MISSING_PENALTY,
    fallback_used=True,
)
return gemini_result
```

Circuit-hit logs are `info`, not `warning/error`.

---

## 8. Gemini Call Sites

Gemini is called in two enrichment phases.

### 8.1 `DataGatherer._try_gemini_search()`

Before Gemini search:

```python
state = self.provider_circuit.get("gemini")
if state is not None:
    logger.info(
        "provider_circuit.hit",
        provider="gemini",
        reason=state.reason,
        retry_after_sec=self.provider_circuit.retry_after_sec("gemini"),
        call_site="data_gatherer.gemini_search",
    )
    return None
```

On Gemini operator exception:

```python
state = self.provider_circuit.open(
    "gemini",
    kind="operator",
    reason=classify_provider_operator_reason(exc),
    detail=str(exc),
)
if state is not None:
    logger.error(
        "provider_circuit.opened",
        provider="gemini",
        kind=state.kind,
        reason=state.reason,
        retry_after_sec=state.retry_at - time.monotonic(),
        error=str(exc),
    )
```

Search fallback continues to Serp/Grok only if those providers are available.

### 8.2 `SignalExtractor.extract()`

Before Gemini synthesis or extraction call:

```python
state = self.provider_circuit.get("gemini")
if state is not None:
    raise ProviderCircuitOpenError(provider="gemini", state=state)
```

On Gemini operator exception:

```python
self.provider_circuit.open(
    "gemini",
    kind="operator",
    reason=classify_provider_operator_reason(exc),
    detail=str(exc),
)
raise
```

### 8.3 `DualSignalExtractor.extract()` provider matrix

Current behavior runs Gemini and Grok concurrently. New behavior should avoid
creating tasks for providers with open circuits.

| Gemini circuit | Grok circuit | Behavior |
|----------------|--------------|----------|
| closed | closed | Run both, merge result |
| closed | open | Run Gemini only, return degraded result missing Grok |
| open | closed | Run Grok only, return degraded result missing Gemini |
| open | open | Raise `AllProvidersCircuitOpenError` |

For `open | closed`, implement Grok-only extraction by reusing `_grok_extract()`
and setting metadata:

```python
DegradeMetadata(
    degraded=True,
    missing_sources=("gemini_operator_circuit",),
    penalty_applied=0.08,
    fallback_used=True,
)
```

Grok-only/Gemini-only semantics:

- return the single provider's raw `ExtractedSignal`;
- set `DegradeMetadata.penalty_applied=0.08`;
- `EnrichmentService._build_enriched_event()` applies the metadata penalty to
  `confidence_score`, so the final enriched signal is penalized even though
  `agreement_ratio`, `predicted_yes_probability`, and `source_quality` come from
  the remaining provider.

For `open | open`, do not call either provider.

---

## 9. EnrichmentService Integration

`EnrichmentService.enrich_only()` should keep the existing order:

1. clean signal cache
2. per-market enrichment backoff
3. provider availability preflight
4. gather/build enriched event

Provider availability preflight:

```python
grok_state = self.provider_circuit.get("grok")
gemini_state = self.provider_circuit.get("gemini")
if grok_state is not None and gemini_state is not None:
    return self._make_provider_circuit_error_event(event.market_id, grok_state, gemini_state)
```

Synthetic event:

```python
EnrichedSignalEvent(
    market_id=market_id,
    enrichment_status="error",
    enrichment_source=None,
    agreement_ratio=None,
    confidence_score=None,
    predicted_yes_probability=None,
    source_quality=None,
    raw_payload_ref=None,
    raw_analysis=(
        "provider circuits active; "
        f"grok={grok_state.reason} retry_after={...}; "
        f"gemini={gemini_state.reason} retry_after={...}"
    ),
    degraded=True,
    missing_sources=["grok_operator_circuit", "gemini_operator_circuit"],
    penalty_applied=0.0,
    fallback_used=True,
)
```

Store per-market enrichment backoff for this synthetic error only if existing
behavior requires it. Preferred behavior:

- do not store per-market backoff when both provider circuits are open;
- provider circuit itself controls retry timing.

---

## 10. Constructor Wiring and Ownership

The live runtime must use one shared `ProviderCircuitBreaker` instance across
all enrichment components. A separate breaker per class would not stop provider
spam because one call site could open the circuit while another call site keeps
calling the same provider.

### 10.1 Ownership

Live/headless construction owns the shared instance:

```python
provider_circuit = ProviderCircuitBreaker(
    operator_ttl_sec=settings.provider_operator_circuit_ttl_sec,
    transient_ttl_sec=settings.provider_transient_circuit_ttl_sec,
)
```

Pass the same object to:

- `DataGatherer`
- `SignalExtractor`
- `DualSignalExtractor`
- `EnrichmentService`
- `LiveTradingRuntime` if runtime needs status snapshots directly

### 10.2 Constructor changes

`DataGatherer`:

```python
class DataGatherer:
    def __init__(
        self,
        serp_client: SerpApiClient,
        grok_client: GrokClient,
        pytrends_adapter: PyTrendsAdapter,
        gemini_client: GeminiTextClient | None = None,
        grok_search_max_results: int = 20,
        serp_min_results_for_primary: int = 3,
        serp_min_relevance_for_primary: float = 0.12,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
```

`SignalExtractor`:

```python
class SignalExtractor:
    def __init__(
        self,
        gemini_client: GeminiTextClient,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.gemini_client = gemini_client
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
```

`DualSignalExtractor`:

```python
class DualSignalExtractor:
    def __init__(
        self,
        gemini_extractor: SignalExtractor,
        grok_client: GrokClient,
        grok_search_max_results: int = 20,
        grok_extract_timeout_sec: float | None = DEFAULT_GROK_EXTRACT_TIMEOUT_SEC,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
```

`EnrichmentService`:

```python
class EnrichmentService:
    def __init__(
        self,
        data_gatherer: DataGatherer,
        extractor: SignalExtractor,
        publisher: Any,
        table: Any | None = None,
        event_bus: Any | None = None,
        signal_cache_ttl_sec: float = 300.0,
        enrichment_backoff_ttl_sec: float = 120.0,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.provider_circuit = provider_circuit or ProviderCircuitBreaker(operator_ttl_sec=0)
```

`EnrichmentService` uses the breaker only for both-provider preflight and
synthetic error metadata. It should not be responsible for opening provider
circuits from raw API exceptions; call sites that catch provider exceptions
should open them.

`LiveTradingRuntime`:

```python
class LiveTradingRuntime:
    def __init__(
        ...,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self._provider_circuit = provider_circuit
```

Runtime uses the breaker for status payload only. It should not duplicate the
provider classification logic.

### 10.3 Default/fallback behavior

For non-live tests and SQS paths, passing `None` creates a disabled local breaker
with `operator_ttl_sec=0`. This preserves existing behavior unless the caller
explicitly wires a shared breaker.

### 10.4 Headless wiring sketch

```python
provider_circuit = ProviderCircuitBreaker(
    operator_ttl_sec=settings.provider_operator_circuit_ttl_sec,
    transient_ttl_sec=settings.provider_transient_circuit_ttl_sec,
)

gemini_extractor = SignalExtractor(
    gemini_client=gemini_client,
    provider_circuit=provider_circuit,
)
extractor = DualSignalExtractor(
    gemini_extractor=gemini_extractor,
    grok_client=grok_client,
    grok_search_max_results=settings.grok_search_max_results,
    provider_circuit=provider_circuit,
)
data_gatherer = DataGatherer(
    serp_client=serp_client,
    grok_client=grok_client,
    pytrends_adapter=pytrends_adapter,
    gemini_client=gemini_client,
    grok_search_max_results=settings.grok_search_max_results,
    provider_circuit=provider_circuit,
)
enrichment_service = EnrichmentService(
    data_gatherer=data_gatherer,
    extractor=extractor,
    publisher=publisher,
    table=table,
    event_bus=event_bus,
    signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
    enrichment_backoff_ttl_sec=settings.enrichment_backoff_ttl_sec,
    provider_circuit=provider_circuit,
)
runtime = LiveTradingRuntime(
    ...,
    enrichment_service=enrichment_service,
    provider_circuit=provider_circuit,
)
```

---

## 11. Telegram Behavior

### 11.1 Allow-list changes

Add only the global circuit event:

```python
"provider_circuit.opened"
```

Remove or ignore per-market provider operator events:

```python
"dual_extractor.grok_operator_error"
"enrichment.grok_operator_error"
"enrichment.grok_auth_error"
"enrichment.grok_timeout"
"enrichment.gemini_operator_error"
```

If old events remain in code, Telegram should ignore them unless they are
critical and not covered by provider circuit.

Migration note:

- Do not add generic `dual_extractor.grok_failed` or
  `enrichment.grok_fallback_failed` to `_LOG_EVENT_ALLOW`.
- If a temporary branch added those events to `_LOG_EVENT_ALLOW`, remove them
  when provider circuit is wired.
- Provider-specific operator errors should become `provider_circuit.opened`
  plus non-paging `provider_circuit.hit` logs.

### 11.2 Dedupe key

For `provider_circuit.opened`, dedupe globally:

```python
dedupe_key = f"provider_circuit|{provider}|{kind}|{reason}"
```

Do not include `market_id` or raw error body.

### 11.3 Alert TTL

Add:

```python
provider_circuit_alert_ttl_sec: float = 3600.0
```

Telegram should not send the same provider/reason alert more often than this.

Current `TelegramBridge` has one `_dedupe_ttl_sec=60.0` and
`_should_emit_dedup(key)` uses that fixed TTL for every event. Update it to
support per-event TTL:

```python
def _should_emit_dedup(self, key: str, *, ttl_sec: float | None = None) -> bool:
    ttl = self._dedupe_ttl_sec if ttl_sec is None else max(float(ttl_sec), 0.0)
    now = time.monotonic()
    with self._lock:
        stale_keys = [
            k
            for k, ts in self._dedupe_seen.items()
            if now - ts >= self._dedupe_ttls.get(k, self._dedupe_ttl_sec)
        ]
        for stale in stale_keys:
            self._dedupe_seen.pop(stale, None)
            self._dedupe_ttls.pop(stale, None)

        last_seen = self._dedupe_seen.get(key)
        if last_seen is not None and (now - last_seen) < ttl:
            return False
        self._dedupe_seen[key] = now
        self._dedupe_ttls[key] = ttl
        return True
```

Add:

```python
self._dedupe_ttls: dict[str, float] = {}
self._provider_circuit_alert_ttl_sec = max(float(provider_circuit_alert_ttl_sec), 1.0)
```

When `event == "provider_circuit.opened"`, use:

```python
dedupe_key = f"provider_circuit|{provider}|{kind}|{reason}"
if not self._should_emit_dedup(dedupe_key, ttl_sec=self._provider_circuit_alert_ttl_sec):
    return
```

All existing log events can keep calling `_should_emit_dedup(dedupe_key)` and
therefore keep the current 60s default.

Recommended Telegram text:

```text
🚨 [ERROR] [LIVE-BOT] Provider circuit opened
Provider: GROK
Reason: quota
Retry after: 60m
Action: Grok calls disabled temporarily; enrichment continues degraded when possible
```

Circuit-hit logs should not page Telegram.

---

## 12. Runtime Status

`LIVE_STATUS` should expose provider circuit state:

```python
{
    "grok_status": "LOCKED" | "IDLE" | "RUNNING",
    "gemini_status": "LOCKED" | "IDLE" | "RUNNING",
    "provider_circuits": {
        "grok": {
            "open": true,
            "reason": "quota",
            "retry_after_sec": 3521.4,
        },
        "gemini": {
            "open": false,
        },
    },
}
```

The existing Telegram summary can show:

```text
Grok: LOCKED quota retry=58m
Gemini: IDLE
```

---

## 13. Open Order Enrichment Gate

This gate is separate from provider circuits.

- Provider circuit answers: "Is this provider temporarily disabled because it
  failed account-wide?"
- Open order gate answers: "Should the bot spend API budget looking for new
  entries while a trade is already active?"

### 13.1 Behavior

Before selecting/enriching new candidates in `LiveTradingRuntime.run_cycle()`:

```python
active_orders = await self._open_orders_snapshot()
if self._skip_new_enrichment_due_to_open_orders(active_orders):
    logger.info(
        "live.enrichment_skipped_open_orders",
        open_orders_count=len(active_orders),
        reason="active_open_orders",
    )
    self._publish_live_status(
        engine_state="RUNNING",
        scan_state="IDLE",
        grok_status=self._provider_status("grok"),
        gemini_status=self._provider_status("gemini"),
        open_orders_count=len(active_orders),
        enrichment_paused_reason="active_open_orders",
    )
    return
```

Expected behavior:

| Open orders/active positions | Provider circuit | New market enrichment | Grok/Gemini calls |
|------------------------------|------------------|-----------------------|-------------------|
| yes | any state | skipped | no |
| no | provider closed | normal pipeline | yes, subject to cache/backoff |
| no | provider open | normal pipeline with provider skipped | no calls to locked provider |
| no | both providers open | synthetic enrichment error | no |

### 13.2 What counts as active

The gate should treat any of these as active:

- open maker order on book;
- accepted/live order not filled/cancelled/expired;
- live position being managed by TP/position lifecycle;
- TP cancellation/repost state in progress.

Do not block new enrichment for terminal states:

- `FILLED` with no active position lifecycle;
- `CANCELLED`;
- `EXPIRED`;
- local `SKIPPED`;
- failed order that never became live.

### 13.3 Placement

The check must happen before:

1. candidate window selection;
2. `EnrichmentService.enrich_only()`;
3. `DataGatherer.gather()`;
4. `DualSignalExtractor.extract()`.

This guarantees expensive providers are not called while an existing trade is
being managed.

### 13.4 Config

Add:

```python
skip_new_enrichment_when_open_orders: bool = True
```

Add to `.env.example`:

```dotenv
SKIP_NEW_ENRICHMENT_WHEN_OPEN_ORDERS=true
```

If disabled, runtime keeps the old behavior and may enrich new markets while
orders are open.

### 13.5 Telegram/logging

This is expected control flow, not an error.

- Log: `live.enrichment_skipped_open_orders` at `info`.
- Telegram: do not send an error alert.
- Summary/status may show:

```text
Enrichment: PAUSED active_open_orders
Open orders: 1
Grok: IDLE
Gemini: IDLE
```

---

## 14. Settings

Add to `src/config.py`:

```python
provider_operator_circuit_ttl_sec: float = 3600.0
provider_transient_circuit_ttl_sec: float = 0.0
provider_circuit_alert_ttl_sec: float = 3600.0
grok_disable_on_operator_error: bool = True
gemini_disable_on_operator_error: bool = True
skip_new_enrichment_when_open_orders: bool = True
```

Add to `.env.example`:

```dotenv
# Provider-wide expensive API circuit breakers
PROVIDER_OPERATOR_CIRCUIT_TTL_SEC=3600
PROVIDER_TRANSIENT_CIRCUIT_TTL_SEC=0
PROVIDER_CIRCUIT_ALERT_TTL_SEC=3600
GROK_DISABLE_ON_OPERATOR_ERROR=true
GEMINI_DISABLE_ON_OPERATOR_ERROR=true
SKIP_NEW_ENRICHMENT_WHEN_OPEN_ORDERS=true
```

Operational recommendation for EC2:

```dotenv
PROVIDER_OPERATOR_CIRCUIT_TTL_SEC=3600
PROVIDER_CIRCUIT_ALERT_TTL_SEC=3600
```

---

## 15. File Map

| File | Required | Change |
|------|----------|--------|
| `src/config.py` | Yes | Add provider circuit TTL/settings |
| `.env.example` | Yes | Document provider circuit settings |
| `src/enrichment/provider_circuit.py` | Yes | Add circuit state, classifier helpers, exceptions |
| `src/enrichment/data_gatherer.py` | Yes | Check/open circuit around Gemini search and Grok fallback |
| `src/enrichment/signal_extractor.py` | Yes | Check/open Gemini circuit around synthesis/extraction |
| `src/enrichment/dual_signal_extractor.py` | Yes | Skip provider tasks when circuit open; support Grok-only/Gemini-only |
| `src/enrichment/enrichment_service.py` | Yes | Synthetic error when both expensive providers are circuit-open |
| `src/live_trading/headless.py` | Yes | Build and inject shared `ProviderCircuitBreaker` |
| `src/live_trading/runtime.py` | Yes | Surface circuit state in status payload; skip new enrichment while open orders/positions are active |
| `src/live_trading/telegram_bridge.py` | Yes | Global provider alert dedupe and summary display |
| `src/gui/__main__.py` | If live GUI uses same path | Wire shared circuit into live enrichment service |
| `tests/enrichment/test_provider_circuit.py` | Yes | Unit tests for state/classification |
| `tests/enrichment/test_data_gatherer.py` | Yes | No provider calls while circuit open |
| `tests/enrichment/test_dual_signal_extractor.py` | Yes | Provider matrix behavior |
| `tests/enrichment/test_enrichment_service.py` | Yes | Both-provider synthetic error |
| `tests/live_trading/test_telegram_bridge.py` | Yes | Global dedupe, no market spam |
| `tests/live_trading/test_runtime.py` | Yes | Status includes provider circuit state |

---

## 16. Testing Strategy

### 16.1 Circuit unit tests

| Test | Expected |
|------|----------|
| `test_provider_circuit_opens_for_operator_ttl` | State stored with retry time about 3600s |
| `test_provider_circuit_disabled_when_ttl_zero` | `open()` returns `None`, no state |
| `test_provider_circuit_expires` | `get()` clears state after retry time |
| `test_provider_circuit_open_error_carries_provider_and_state` | Exception exposes provider/state |
| `test_all_providers_circuit_open_error_carries_states` | Exception exposes provider state map |
| `test_provider_operator_classifier_billing_markers` | billing/credit/quota/spending text maps to operator |
| `test_provider_operator_classifier_http_402` | 402 maps to billing/operator |
| `test_provider_operator_classifier_precedence` | auth/billing/resource/rate-limit produce stable reasons |

### 16.2 Grok behavior tests

| Test | Expected |
|------|----------|
| `test_grok_fallback_skips_when_circuit_open` | Does not call `get_latest_model()` or chat |
| `test_grok_operator_error_opens_circuit` | Quota error opens Grok circuit for 1h |
| `test_dual_extractor_grok_circuit_returns_gemini_only` | Gemini result returned with missing `grok_operator_circuit` |
| `test_dual_extractor_grok_operator_error_opens_circuit_once` | Subsequent market skips Grok call |

### 16.3 Gemini behavior tests

| Test | Expected |
|------|----------|
| `test_gemini_search_skips_when_circuit_open` | Does not call Gemini search |
| `test_gemini_operator_error_opens_circuit` | Gemini quota/auth error opens Gemini circuit |
| `test_dual_extractor_gemini_circuit_returns_grok_only` | Grok result returned with missing `gemini_operator_circuit` |
| `test_signal_extractor_gemini_circuit_blocks_synthesis_and_extraction` | No Gemini calls while open |

### 16.4 Both-provider tests

| Test | Expected |
|------|----------|
| `test_enrich_only_both_provider_circuits_returns_synthetic_error` | No gather/extract provider calls |
| `test_both_provider_circuit_error_does_not_store_market_backoff` | Provider circuit controls retry |
| `test_runtime_status_reports_provider_circuits` | `grok_status`/`gemini_status` show `LOCKED` |

### 16.5 Telegram tests

| Test | Expected |
|------|----------|
| `test_provider_circuit_alert_dedupes_without_market_id` | Multiple markets produce one alert |
| `test_provider_circuit_alert_uses_provider_alert_ttl` | Alert dedupe uses 3600s, not default 60s |
| `test_default_log_dedupe_ttl_remains_60s` | Existing log events keep current short dedupe |
| `test_provider_circuit_hit_does_not_page` | `provider_circuit.hit` ignored |
| `test_old_grok_operator_events_ignored_when_circuit_enabled` | No per-market Grok spam |
| `test_provider_circuit_summary_includes_retry_after` | Summary shows locked provider/retry |

### 16.6 Open order gate tests

| Test | Expected |
|------|----------|
| `test_run_cycle_skips_enrichment_when_open_order_active` | `enrich_only()` is not called |
| `test_run_cycle_skips_candidate_selection_when_open_order_active` | Candidate provider/search not called if gate can be checked first |
| `test_open_order_gate_does_not_page_telegram` | No error Telegram message |
| `test_open_order_gate_status_reports_paused_reason` | Status has `enrichment_paused_reason="active_open_orders"` |
| `test_open_order_gate_disabled_keeps_existing_behavior` | With config false, enrichment can proceed |
| `test_terminal_orders_do_not_block_enrichment` | Cancelled/expired/skipped orders do not pause enrichment |

---

## 17. Operational Behavior Matrix

| Scenario | Grok calls | Gemini calls | Telegram |
|----------|------------|--------------|----------|
| Active open order exists | No | No | No error; status/summary paused |
| Grok quota error first seen | One failed call | Continue Gemini | One global Grok circuit alert |
| Grok circuit active, Gemini healthy | No Grok calls | Yes | No repeat errors |
| Gemini quota error first seen | Continue Grok if available | One failed call | One global Gemini circuit alert |
| Gemini circuit active, Grok healthy | Yes | No Gemini calls | No repeat errors |
| Both circuits active | No Grok calls | No Gemini calls | No repeat errors; runtime status shows both locked |
| Circuit TTL expires | Provider retried normally | Provider retried normally | New alert only if provider fails again |

---

## 18. Implementation Order

1. Add config fields and `.env.example` entries.
2. Add `src/enrichment/provider_circuit.py` with state, exceptions, and
   classifier helpers.
3. Inject a shared `ProviderCircuitBreaker` in headless/default live service
   construction.
4. Wire circuit checks/opening in `DataGatherer` for Gemini search and Grok
   fallback.
5. Wire circuit checks/opening in `SignalExtractor` for Gemini synthesis and
   extraction.
6. Update `DualSignalExtractor` to avoid creating tasks for open providers and
   support Gemini-only/Grok-only matrices.
7. Add `EnrichmentService` both-provider synthetic error preflight.
8. Add open order/active position enrichment gate before candidate enrichment in
   `LiveTradingRuntime.run_cycle()`.
9. Update runtime status payload with provider circuit states and enrichment
   pause reason.
10. Update Telegram bridge to alert on `provider_circuit.opened` with global
   dedupe and ignore per-market provider operator spam.
11. Add tests listed above.
12. Run:

```bash
pytest tests/enrichment/test_provider_circuit.py \
  tests/enrichment/test_data_gatherer.py \
  tests/enrichment/test_dual_signal_extractor.py \
  tests/enrichment/test_enrichment_service.py \
  tests/live_trading/test_runtime.py \
  tests/live_trading/test_telegram_bridge.py -q
```

---

## 19. Acceptance Criteria

1. A Grok spending-limit error sends at most one Telegram alert per hour.
2. After the first Grok spending-limit error, the next market does not call Grok.
3. A Gemini quota/auth/resource error sends at most one Telegram alert per hour.
4. After the first Gemini operator error, the next market does not call Gemini.
5. If only Grok is locked, Gemini-only enrichment can continue degraded.
6. If only Gemini is locked, Grok-only enrichment can continue degraded.
7. If both Grok and Gemini are locked, enrichment returns a synthetic error
   without calling either provider.
8. Runtime status and Telegram summary show locked providers and retry time.
9. Per-market enrichment backoff remains in place for market/result quality
   issues and does not replace provider-wide circuits.
10. While there is an active open order/position, runtime does not enrich new
    markets and does not call Grok/Gemini for new entries.
11. When open orders/positions clear, runtime resumes normal enrichment subject
    to provider circuit state, signal cache, and enrichment backoff.
