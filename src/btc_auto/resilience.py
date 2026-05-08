from __future__ import annotations

import asyncio
import functools
import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import httpx

_LOGGER = logging.getLogger(__name__)


def retry_async(max_attempts: int = 3, base_delay: float = 0.1, max_delay: float = 5.0):
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            last_exc: BaseException | None = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    last_exc = exc
                    if attempt < max_attempts:
                        delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                        _LOGGER.warning(
                            "[resilience] retry %d/%d %s after %.2fs: %s",
                            attempt, max_attempts, func.__name__, delay, exc,
                        )
                        await asyncio.sleep(delay)
            raise last_exc  # type: ignore[misc]
        return wrapper
    return decorator


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        timeout_sec: float = 30.0,
    ) -> None:
        self.name = name
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._successes = 0
        self._last_failure: datetime | None = None
        self._lock = asyncio.Lock()
        self._failure_threshold = failure_threshold
        self._success_threshold = success_threshold
        self._timeout_sec = timeout_sec

    @property
    def state(self) -> CircuitState:
        return self._state

    async def _allow(self) -> bool:
        async with self._lock:
            if self._state == CircuitState.CLOSED:
                return True
            if self._state == CircuitState.OPEN:
                if self._last_failure is not None:
                    elapsed = (datetime.now(timezone.utc) - self._last_failure).total_seconds()
                    if elapsed >= self._timeout_sec:
                        self._state = CircuitState.HALF_OPEN
                        self._successes = 0
                        _LOGGER.info("[CircuitBreaker] %s OPEN -> HALF_OPEN", self.name)
                        return True
                return False
            return True

    async def _on_success(self) -> None:
        async with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._successes += 1
                if self._successes >= self._success_threshold:
                    self._state = CircuitState.CLOSED
                    self._failures = 0
                    _LOGGER.info("[CircuitBreaker] %s HALF_OPEN -> CLOSED", self.name)
            elif self._state == CircuitState.CLOSED:
                self._failures = 0

    async def _on_failure(self) -> None:
        async with self._lock:
            self._failures += 1
            self._last_failure = datetime.now(timezone.utc)
            if self._state == CircuitState.CLOSED and self._failures >= self._failure_threshold:
                self._state = CircuitState.OPEN
                _LOGGER.warning("[CircuitBreaker] %s CLOSED -> OPEN (failures=%d)", self.name, self._failures)
            elif self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                _LOGGER.warning("[CircuitBreaker] %s HALF_OPEN -> OPEN", self.name)

    async def __call__(self, func, *args: Any, **kwargs: Any) -> Any:
        if not await self._allow():
            raise RuntimeError(f"[CircuitBreaker] {self.name} OPEN - call rejected")
        try:
            result = await func(*args, **kwargs)
            await self._on_success()
            return result
        except Exception:
            await self._on_failure()
            raise


class OrderValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


class OrderValidator:
    def __init__(
        self,
        max_order_usdc: float = 500.0,
        min_order_usdc: float = 1.0,
        max_slippage_pct: float = 2.0,
        max_position_usdc: float = 1000.0,
        enabled: bool = True,
    ) -> None:
        self.max_order_usdc = max_order_usdc
        self.min_order_usdc = min_order_usdc
        self.max_slippage_pct = max_slippage_pct
        self.max_position_usdc = max_position_usdc
        self.enabled = enabled

    def validate(
        self,
        *,
        price: float,
        qty: float,
        expected_price: float | None = None,
        balance: float | None = None,
        current_position_usdc: float = 0.0,
    ) -> None:
        if not self.enabled:
            return
        errors: list[str] = []
        value = price * qty
        if not (0.0 < price < 1.0):
            errors.append(f"price out of range: {price}")
        if value < self.min_order_usdc:
            errors.append(f"order too small: ${value:.2f}")
        if value > self.max_order_usdc:
            errors.append(f"order too large: ${value:.2f}")
        if balance is not None and value > balance:
            errors.append(f"insufficient balance: ${value:.2f} > ${balance:.2f}")
        if current_position_usdc + value > self.max_position_usdc:
            errors.append(f"position limit: ${current_position_usdc + value:.2f} > ${self.max_position_usdc:.2f}")
        if expected_price is not None and expected_price > 0:
            slip = abs(price - expected_price) / expected_price * 100
            if slip > self.max_slippage_pct:
                errors.append(f"slippage {slip:.2f}% > {self.max_slippage_pct}%")
        if errors:
            raise OrderValidationError(errors)
