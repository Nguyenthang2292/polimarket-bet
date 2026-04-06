from __future__ import annotations

import time

import pytest

from src.enrichment.provider_mesh.budget import BudgetExhaustedError, BudgetManager
from src.enrichment.provider_mesh.cache import ShortCache
from src.enrichment.provider_mesh.circuit_breaker import BreakerState, KeyCircuitBreaker
from src.enrichment.provider_mesh.degrade import DegradeEvaluator
from src.enrichment.provider_mesh.facade import ProviderMeshFacade
from src.enrichment.provider_mesh.models import RoutedCallOutcome
from src.enrichment.serp_client import SerpResult


class _StaticTime:
    def __init__(self) -> None:
        self.value = 0.0

    def now(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class _FakeSerpRouter:
    def __init__(self, payloads: list[list[SerpResult] | Exception]) -> None:
        self._payloads = payloads

    async def execute(self, **_kwargs: object) -> RoutedCallOutcome[list[SerpResult]]:
        if not self._payloads:
            raise RuntimeError("No payload configured")
        payload = self._payloads.pop(0)
        if isinstance(payload, Exception):
            raise payload
        return RoutedCallOutcome(
            value=payload,
            selected_key="key-1234",
            attempt_count=1,
            hedged=False,
        )


def test_budget_manager_raises_when_deadline_exhausted() -> None:
    clock = _StaticTime()
    budget = BudgetManager(global_deadline_ms=500, headroom_ms=200, time_source=clock.now)

    clock.advance(0.45)
    with pytest.raises(BudgetExhaustedError):
        budget.allocate(max_stage_ms=300)


def test_short_cache_supports_stale_if_error() -> None:
    clock = _StaticTime()
    cache: ShortCache[str] = ShortCache(time_source=clock.now)

    cache.set(key="k", value="value-1", ttl_seconds=1.0, stale_if_error_seconds=2.0)
    assert cache.get_fresh("k") == "value-1"

    clock.advance(1.2)
    assert cache.get_fresh("k") is None
    assert cache.get_stale("k") == "value-1"

    clock.advance(2.0)
    assert cache.get_stale("k") is None


def test_circuit_breaker_opens_after_consecutive_timeouts() -> None:
    breaker = KeyCircuitBreaker(timeout_threshold=3, min_requests=8)
    assert breaker.state == BreakerState.CLOSED

    breaker.record_failure(kind="timeout", latency_ms=100.0)
    breaker.record_failure(kind="timeout", latency_ms=150.0)
    assert breaker.state == BreakerState.CLOSED

    breaker.record_failure(kind="timeout", latency_ms=200.0)
    assert breaker.state == BreakerState.OPEN


def test_degrade_evaluator_caps_penalty() -> None:
    evaluator = DegradeEvaluator(max_penalty=0.35)
    penalty = evaluator.penalty_for(["grok", "serp_gemini", "gemini_search"])
    assert penalty == pytest.approx(0.34)

    metadata = evaluator.metadata(missing_sources=["grok", "serp_gemini"], fallback_used=True)
    assert metadata.degraded is True
    assert metadata.penalty_applied == pytest.approx(0.26)
    assert metadata.fallback_used is True


@pytest.mark.asyncio
async def test_provider_mesh_facade_returns_stale_cache_on_serp_error() -> None:
    facade = ProviderMeshFacade(
        serp_keys=["serp-key-1"],
        gemini_keys=[],
        gemini_model="auto",
        serp_max_results=10,
        serp_timeout_seconds=10.0,
        global_deadline_ms=20_000,
        headroom_ms=2_000,
        stage_serp_timeout_ms=7_000,
        stage_gemini_timeout_ms=9_000,
        serp_attempt_timeouts_ms=[3_000, 2_000],
        gemini_attempt_timeouts_ms=[4_000, 3_000],
        serp_hedge_delay_ms=350,
        gemini_hedge_delay_ms=500,
        hedging_enabled=True,
        serp_cache_ttl_seconds=60,
        serp_cache_stale_seconds=120,
        gemini_cache_ttl_seconds=45,
        gemini_cache_stale_seconds=90,
        breaker_timeout_threshold=5,
        breaker_fail_rate_threshold=0.35,
        breaker_min_requests=8,
        breaker_window_seconds=30,
        breaker_open_cooldown_seconds=20,
        breaker_half_open_probe_requests=2,
    )

    fresh_payload = [
        SerpResult(
            title="A",
            snippet="B",
            source="S",
            link="https://example.com",
            published_date=None,
        )
    ]

    # First call populates fresh cache.
    facade._serp_router = _FakeSerpRouter([fresh_payload])  # type: ignore[assignment]
    first = await facade.fetch_serp_news("Team A vs Team B")
    assert first.metadata.degraded is False
    assert first.metadata.cache_state == "miss"
    assert first.value == fresh_payload

    # Force cache entry to stale-only and simulate provider failure.
    cache_key = facade._normalize_query("Team A vs Team B")
    stale = facade._serp_cache.get_stale(cache_key)
    assert stale == fresh_payload
    facade._serp_cache.set(
        key=cache_key,
        value=fresh_payload,
        ttl_seconds=0.0,
        stale_if_error_seconds=60.0,
    )
    time.sleep(0.01)

    facade._serp_router = _FakeSerpRouter([TimeoutError("timeout")])  # type: ignore[assignment]
    second = await facade.fetch_serp_news("Team A vs Team B")

    assert second.value == fresh_payload
    assert second.metadata.degraded is True
    assert second.metadata.cache_state == "stale-if-error"
    assert "serp" in second.metadata.missing_sources

    await facade.shutdown()
