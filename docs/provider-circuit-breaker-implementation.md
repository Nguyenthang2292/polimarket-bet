"""Provider API Circuit Breaker Implementation.

Overview
========

Implements a circuit breaker pattern to detect and mitigate account-wide provider
API failures (auth, billing, quota exhaustion). Distinct from the provider mesh,
which handles transient failures via retries and fallbacks.

Problems Solved
===============

1. Expensive Cascading Retries
   - Without circuit breaker: Each market candidate triggers expensive API calls
     even when provider is down (e.g., quota exhausted, billing issue)
   - With circuit breaker: After N operator errors, circuit opens and short-circuits
     subsequent requests, saving thousands in API costs

2. Account-Wide Failures Detection
   - Auth errors (invalid API key) indicate the account can't access the provider
   - Billing/quota errors indicate account constraints that won't resolve via retries
   - Resource exhaustion indicates provider-side limits on our account
   - Circuit breaker routes these to fallback providers instead of wasting API calls

3. Recovery Without Manual Intervention
   - Circuit opens on operator errors
   - After TTL (default 1 hour), circuit enters half-open state
   - Probe requests test provider recovery
   - If healthy, circuit closes automatically

Architecture
============

Circuit Breaker States

~~~~~~~~~~~~~~~~~~~~~~
CLOSED (normal)
  - All requests pass through
  - Operator errors are detected and logged
  - After N errors, circuit opens

OPEN (provider down)
  - All requests immediately return ProviderCircuitOpenError
  - Short-circuits expensive API calls
  - After TTL, transitions to HALF_OPEN
  - Example: GROK_OPERATOR_TTL_SEC = 3600 (1 hour)

HALF_OPEN (testing recovery)
  - Allow up to N probe requests (default 2)
  - If any succeed, circuit closes
  - If any fail with operator error, circuit opens again

Core Types
~~~~~~~~~~
class CircuitBreakerState(NamedTuple):
  - provider: str (grok, gemini, serp)
  - kind: str (operator, transient)
  - reason: str (quota, auth, billing, rate_limit, resource_exhausted, timeout)
  - detail: str | None (truncated error message)
  - opened_at: float (unix timestamp)
  - retry_at: float (unix timestamp)

class ProviderCircuitBreaker:
  - open(provider, kind, reason, detail) -> State | None
  - get(provider) -> State | None
  - is_open(provider) -> bool
  - retry_after_sec(provider) -> float | None

Error Classification
~~~~~~~~~~~~~~~~~~~~
Operator Errors (circuit opens):
  - Auth: 401, 403, "unauthorized", "invalid api key", "forbidden"
  - Billing: 402, "billing", "payment", "balance", "spend limit"
  - Quota: "quota exhausted", "exhausted"
  - Rate Limit: 429, "rate limit", "too many requests"
  - Resource Exhausted: "resource has been exhausted"

Transient Errors (retry, don't open):
  - Timeout, connection errors, 5xx errors, etc.

Configuration
=============
From src/config.py (Settings):

  # TTL for operator error circuits (seconds)
  provider_circuit_grok_operator_ttl_sec: float = 3600.0
  provider_circuit_gemini_operator_ttl_sec: float = 3600.0
  provider_circuit_serp_operator_ttl_sec: float = 3600.0

  # TTL for transient error circuits (disabled by default)
  provider_circuit_transient_ttl_sec: float = 0.0

  # Enable/disable circuit breaker
  provider_circuit_enabled: bool = True

  # Gate circuit breaker state propagation to order logic
  provider_circuit_open_order_gate_enabled: bool = True

Integration Points
==================

1. Data Gatherer (enrichment/data_gatherer.py)
   Provider calls wrapped with circuit checks:
   - serp_client.search_news() -> check circuit before, handle open exception
   - grok_client.search() -> check circuit, open on operator error
   - gemini_client.generate() -> check circuit, open on operator error

2. Enrichment Service (enrichment/enrichment_service.py)
   - Accepts optional circuit_breaker in __init__
   - Wired from headless.py via build_circuit_breaker()
   - Passed to data_gatherer for integration

3. Headless Bootstrap (live_trading/headless.py)
   - Calls build_circuit_breaker() if settings.provider_circuit_enabled
   - Passes circuit_breaker to EnrichmentService.__init__

4. Provider Breaker Instances (enrichment/provider_breaker_instances.py)
   - build_circuit_breaker() creates ProviderCircuitBreaker with TTLs from settings
   - Supports per-provider TTLs (grok, gemini, serp)
   - Transient circuits disabled by default (ttl=0)

5. Circuit Integration (enrichment/provider_circuit_integration.py)
   - check_provider_circuits(): Validate all required providers open
   - handle_provider_error(): Open circuit on operator error
   - apply_circuit_state(): Mark data as degraded if circuit open

Example: Grok Provider with Quota Exhaustion
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Timeline:
  T=0: grok_client.search() fails with "quota exhausted"
       is_provider_operator_error(exc) -> True
       classify_provider_operator_reason(exc) -> "quota"
       circuit_breaker.open("grok", reason="quota")

  T=1-3600: circuit_breaker.is_open("grok") -> True
             subsequent grok_client calls raise ProviderCircuitOpenError
             data_gatherer falls back to serp/gemini

  T=3600: circuit_breaker.get("grok") -> None (TTL expired)
          circuit is closed, allows probe requests

  T=3601: grok_client test call succeeds
          circuit_breaker.close() (implicit, via retry_at)

Degraded Data Flow
==================

When circuit is open:

  1. check_provider_circuits() finds open grok circuit
  2. Raises AllProvidersCircuitOpenError
  3. data_gatherer catches, triggers degraded mode:
     - gathered.degraded = True
     - gathered.missing_sources += ["grok"]
     - gathered.penalty_applied += 0.25
     - gathered.fallback_used = True
  4. EnrichedSignalEvent is marked with degraded flag
  5. Signal extraction continues with available data

Order Gate Integration
======================

When provider_circuit_open_order_gate_enabled = True:

- Orders blocked if circuit open (TBD in order manager)
- Can be disabled if fallback enrichment is trusted

Monitoring & Observability
===========================

Log Events:
  provider.circuit_opened:
    provider: str
    reason: str (quota, auth, billing, rate_limit, resource_exhausted)
    detail: str (truncated error)
    retry_after_sec: float

  enrichment.data_degraded:
    market_id: str
    missing_sources: list[str]
    penalty_applied: float
    reason: str

Testing
=======

File: tests/enrichment/test_provider_circuit.py

- Test circuit state machine (CLOSED -> OPEN -> HALF_OPEN -> CLOSED)
- Test TTL expiration and recovery
- Test operator error classification
- Test multiple providers independent circuits

Run tests:
  pytest tests/enrichment/test_provider_circuit.py -v

Future Enhancements
===================

1. Half-open probe request logic (currently placeholder)
2. Exponential backoff for repeated operator errors
3. Provider-specific failure budgets (allow some errors before opening)
4. Metrics export (Prometheus)
5. Manual circuit breaker management (CLI to reset circuits)
6. Order gate integration with order manager
"""
