from __future__ import annotations

import asyncio
import re
import random
import time
from typing import Awaitable, Callable, Generic, TypeVar

from src.enrichment.provider_mesh.circuit_breaker import KeyCircuitBreaker
from src.enrichment.provider_mesh.key_pool import KeyPool
from src.enrichment.provider_mesh.models import RoutedCallOutcome

T = TypeVar("T")

RetryablePredicate = Callable[[Exception], bool]
ProviderCall = Callable[[str, float], Awaitable[T]]
TaskFactory = Callable[[Awaitable[tuple[T, float]]], asyncio.Task[tuple[T, float]]]


class AllKeysOpenError(RuntimeError):
    """Raised when no key is currently available for the provider."""


class ProviderRouter(Generic[T]):
    def __init__(
        self,
        *,
        provider_name: str,
        key_pool: KeyPool,
        breakers: dict[str, KeyCircuitBreaker],
        hedge_enabled: bool = True,
        task_factory: TaskFactory | None = None,
        time_source: Callable[[], float] | None = None,
    ) -> None:
        self._provider_name = provider_name
        self._key_pool = key_pool
        self._breakers = breakers
        self._hedge_enabled = hedge_enabled
        self._task_factory = task_factory or asyncio.create_task
        self._time_source = time_source or time.monotonic

    async def execute(
        self,
        *,
        call: ProviderCall[T],
        per_attempt_timeouts: list[float],
        hedge_delay_seconds: float,
        retryable: RetryablePredicate,
        backoff_seconds: float = 0.2,
    ) -> RoutedCallOutcome[T]:
        if not per_attempt_timeouts:
            raise ValueError(f"{self._provider_name}: per_attempt_timeouts is empty")

        collected_errors: list[Exception] = []
        hedged_used = False

        for attempt_index, timeout_seconds in enumerate(per_attempt_timeouts, start=1):
            primary_key = self._pick_key(exclude=set())
            tasks: dict[asyncio.Task[tuple[T, float]], str] = {}
            tasks[self._task_factory(self._invoke(call, primary_key, timeout_seconds))] = primary_key

            if self._hedge_enabled and hedge_delay_seconds > 0:
                hedge_key = self._try_pick_distinct_key(primary_key)
                if hedge_key is not None:
                    hedged_used = True
                    tasks[
                        self._task_factory(
                            self._invoke_with_delay(
                                call,
                                hedge_key,
                                timeout_seconds,
                                hedge_delay_seconds,
                            ),
                        )
                    ] = hedge_key

            pending = set(tasks.keys())
            attempt_errors: list[Exception] = []

            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for finished in done:
                    key = tasks[finished]
                    try:
                        value, latency_ms = finished.result()
                    except Exception as exc:
                        self._record_failure(key, exc)
                        attempt_errors.append(exc)
                        continue

                    self._breakers[key].record_success(latency_ms)
                    await self._cancel_pending(pending)
                    return RoutedCallOutcome(
                        value=value,
                        selected_key=key,
                        attempt_count=attempt_index,
                        hedged=hedged_used,
                    )

            collected_errors.extend(attempt_errors)
            if attempt_index >= len(per_attempt_timeouts):
                break
            if not any(retryable(exc) for exc in attempt_errors):
                break
            await asyncio.sleep(max(backoff_seconds, 0.0) * attempt_index)

        if collected_errors:
            raise collected_errors[-1]
        raise AllKeysOpenError(f"{self._provider_name}: no key available")

    def _pick_key(self, *, exclude: set[str]) -> str:
        candidates = [
            key
            for key in self._key_pool.keys()
            if key not in exclude and self._breakers[key].allows_request()
        ]
        if not candidates:
            raise AllKeysOpenError(f"{self._provider_name}: all keys are in OPEN state")

        if len(candidates) == 1:
            return candidates[0]

        sampled = random.sample(candidates, k=min(2, len(candidates)))
        return min(sampled, key=lambda key: self._breakers[key].health_score())

    def _try_pick_distinct_key(self, key: str) -> str | None:
        try:
            return self._pick_key(exclude={key})
        except AllKeysOpenError:
            return None

    async def _invoke(self, call: ProviderCall[T], key: str, timeout_seconds: float) -> tuple[T, float]:
        effective_timeout = max(float(timeout_seconds), 0.05)
        started_at = self._time_source()
        value = await asyncio.wait_for(call(key, effective_timeout), timeout=effective_timeout)
        latency_ms = (self._time_source() - started_at) * 1000
        return value, latency_ms

    async def _invoke_with_delay(
        self,
        call: ProviderCall[T],
        key: str,
        timeout_seconds: float,
        delay_seconds: float,
    ) -> tuple[T, float]:
        await asyncio.sleep(max(delay_seconds, 0.0))
        return await self._invoke(call, key, timeout_seconds)

    @staticmethod
    async def _cancel_pending(tasks: set[asyncio.Task[tuple[T, float]]]) -> None:
        if not tasks:
            return
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _record_failure(self, key: str, exc: Exception) -> None:
        kind = self._failure_kind(exc)
        self._breakers[key].record_failure(kind=kind, latency_ms=0.0)

    @staticmethod
    def _failure_kind(exc: Exception) -> str:
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return "timeout"

        text = str(exc).upper()
        if re.search(r"\b5\d{2}\b", text) or "SERVER ERROR" in text:
            return "server_error"
        return "other"
