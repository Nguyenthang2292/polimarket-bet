"""Provider circuit breaker instance factory."""

from __future__ import annotations

from src.config import settings
from src.enrichment.provider_circuit import ProviderCircuitBreaker


def build_circuit_breaker() -> ProviderCircuitBreaker:
    """Create shared provider circuit breaker from runtime settings."""
    return ProviderCircuitBreaker(
        operator_ttl_sec=settings.provider_operator_circuit_ttl_sec,
        transient_ttl_sec=settings.provider_transient_circuit_ttl_sec,
    )
