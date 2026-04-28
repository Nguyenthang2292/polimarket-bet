"""Provider circuit integration for data gathering.

Wraps provider clients with circuit breaker checks. Opens circuit on operator
errors and short-circuits subsequent requests during degradation.

Architecture:
- check_provider_circuits(): Validate all required providers are healthy
- handle_provider_error(): Open circuit on operator errors
- apply_circuit_state(): Apply circuit degradation to gathered data
"""

from __future__ import annotations

import structlog

from src.enrichment.data_gatherer import GatheredData
from src.enrichment.provider_circuit import (
    AllProvidersCircuitOpenError,
    ProviderCircuitBreaker,
    ProviderCircuitOpenError,
    classify_provider_operator_reason,
    is_provider_operator_error,
)

logger = structlog.get_logger()


def check_provider_circuits(
    circuit_breaker: ProviderCircuitBreaker,
    required_providers: list[str] | None = None,
) -> None:
    """Validate all required providers have open circuits.

    Raises AllProvidersCircuitOpenError if circuit is open for any provider.
    """
    if required_providers is None:
        required_providers = ["grok", "gemini"]

    open_circuits = {}
    for provider in required_providers:
        state = circuit_breaker.get(provider)  # type: ignore
        if state is not None:
            open_circuits[provider] = state

    if open_circuits:
        raise AllProvidersCircuitOpenError(open_circuits)


def handle_provider_error(
    circuit_breaker: ProviderCircuitBreaker,
    provider: str,
    exc: BaseException,
    *,
    gate_enabled: bool = True,
) -> None:
    """Open circuit if exception is an operator error.

    Operator errors (auth/billing/quota) indicate account-wide issues that will
    persist across retries. This short-circuits subsequent requests and saves
    expensive API calls during degradation.
    """
    if not gate_enabled or not is_provider_operator_error(exc):
        return

    reason = classify_provider_operator_reason(exc)
    detail = str(exc)[:200]  # Truncate for logging
    state = circuit_breaker.open(
        provider,  # type: ignore
        kind="operator",
        reason=reason,
        detail=detail,
    )
    if state is not None:
        logger.warning(
            "provider.circuit_opened",
            provider=provider,
            reason=reason,
            detail=detail[:50],
            retry_after_sec=state.retry_at - state.opened_at,
        )


def apply_circuit_state(
    gathered: GatheredData,
    circuit_breaker: ProviderCircuitBreaker,
) -> GatheredData:
    """Apply circuit breaker state to gathered data.

    If circuit is open, mark data as degraded and add circuit state to detail.
    """
    grok_state = circuit_breaker.get("grok")  # type: ignore
    gemini_state = circuit_breaker.get("gemini")  # type: ignore

    if grok_state is None and gemini_state is None:
        return gathered

    missing = []
    if grok_state is not None:
        missing.append("grok")
    if gemini_state is not None:
        missing.append("gemini")

    return GatheredData(
        serp_results=gathered.serp_results,
        narrative=gathered.narrative,
        trend_context=gathered.trend_context,
        source_used=gathered.source_used,
        degraded=True,
        missing_sources=gathered.missing_sources + missing,
        penalty_applied=gathered.penalty_applied + 0.25,
        fallback_used=True,
    )
