"""Provider API Circuit Breaker for expensive account-wide provider failures.

Provides circuit state management for Grok and Gemini providers with operator
(billing/quota/auth) error detection and recovery timing.

Architecture:
- ProviderCircuitBreaker: Manages circuit state per provider
- ProviderCircuitState: Immutable state snapshot (reason, retry_at, alert_key)
- Classification: detect operator errors from exceptions and http status codes
- Exceptions: ProviderCircuitOpenError, AllProvidersCircuitOpenError
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from threading import RLock
from typing import Literal

ProviderName = Literal["grok", "gemini", "twitter", "reddit", "comprehend"]
CircuitKind = Literal["operator", "transient"]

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


@dataclass(frozen=True)
class ProviderCircuitState:
    """Immutable snapshot of circuit state."""

    provider: ProviderName
    kind: CircuitKind
    reason: str
    detail: str | None
    opened_at: float
    retry_at: float
    alert_key: str


class ProviderCircuitBreaker:
    """Manages provider-wide circuit state for expensive API providers.

    Circuit opens when an operator error (quota, billing, auth) is detected.
    Circuit closes automatically after the configured TTL (default 900s).
    """

    def __init__(
        self,
        *,
        operator_ttl_sec: float = 900.0,
        transient_ttl_sec: float = 0.0,
    ) -> None:
        self._operator_ttl = max(float(operator_ttl_sec), 0.0)
        self._transient_ttl = max(float(transient_ttl_sec), 0.0)
        self._states: dict[ProviderName, ProviderCircuitState] = {}
        self._lock = RLock()

    def get(self, provider: ProviderName) -> ProviderCircuitState | None:
        """Get current circuit state, or None if expired/closed."""
        with self._lock:
            state = self._states.get(provider)
            if state is None:
                return None
            if time.monotonic() >= state.retry_at:
                self._states.pop(provider, None)
                return None
            return state

    def is_open(self, provider: ProviderName) -> bool:
        """Check if circuit is currently open."""
        return self.get(provider) is not None

    def open(
        self,
        provider: ProviderName,
        *,
        kind: CircuitKind,
        reason: str,
        detail: str | None = None,
    ) -> ProviderCircuitState | None:
        """Open circuit for the given provider.

        Returns the new state, or None if the circuit is disabled (TTL <= 0).
        Overwrites existing state without extending TTL.
        """
        ttl = self._operator_ttl if kind == "operator" else self._transient_ttl
        if ttl <= 0:
            return None

        with self._lock:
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

    def reset(self, provider: ProviderName | None = None) -> dict[ProviderName, ProviderCircuitState]:
        """Close one provider circuit or all circuits and return removed states."""
        with self._lock:
            if provider is not None:
                state = self._states.pop(provider, None)
                return {} if state is None else {provider: state}
            removed = dict(self._states)
            self._states.clear()
            return removed

    def retry_after_sec(self, provider: ProviderName) -> float | None:
        """Get seconds until retry is possible, or None if closed."""
        state = self.get(provider)
        if state is None:
            return None
        return max(state.retry_at - time.monotonic(), 0.0)


class ProviderCircuitOpenError(Exception):
    """Raised when a provider circuit is open and cannot serve requests."""

    def __init__(self, provider: ProviderName, state: ProviderCircuitState) -> None:
        self.provider = provider
        self.state = state
        super().__init__(f"{provider} circuit open: {state.reason}")


class AllProvidersCircuitOpenError(Exception):
    """Raised when all required providers have open circuits."""

    def __init__(self, states: dict[ProviderName, ProviderCircuitState]) -> None:
        self.states = states
        providers = ",".join(sorted(states))
        reasons = ",".join(
            f"{name}={state.reason}" for name, state in sorted(states.items())
        )
        super().__init__(
            f"all provider circuits open: providers={providers}; reasons={reasons}"
        )


def classify_provider_operator_reason(exc: BaseException) -> str:
    """Classify an exception to a provider operator failure reason.

    Returns one of: "api_auth", "api_billing", "quota", "api_rate_limit", "resource_exhausted", "operator_error", "web_auth", "web_rate_limit", "web_captcha", "web_session_expired"
    """
    exc_name = type(exc).__name__

    if exc_name in ("GeminiSessionExpiredError", "GrokSessionExpiredError"):
        return "web_session_expired"
    if exc_name in ("TwitterSessionExpiredError",):
        return "web_session_expired"
    if exc_name in ("GeminiCaptchaError", "GrokCaptchaError"):
        return "web_captcha"
    if exc_name in ("TwitterCaptchaError",):
        return "web_captcha"
    if exc_name in ("GeminiBrowserAuthError", "GrokBrowserAuthError"):
        return "web_auth"
    if exc_name in ("TwitterBrowserAuthError",):
        return "web_auth"
    if exc_name in ("GeminiBrowserRateLimitError", "GrokBrowserRateLimitError"):
        return "web_rate_limit"
    if exc_name in ("TwitterBrowserRateLimitError",):
        return "web_rate_limit"
    if exc_name in ("GeminiAuthError", "GrokAuthError"):
        return "api_auth"
    if exc_name in ("TwitterAuthError",):
        return "api_auth"
    if exc_name in ("GeminiRateLimitError", "GrokRateLimitError"):
        return "api_rate_limit"

    status_code = _extract_status_code(exc)
    text = str(exc).lower()

    if status_code in {401, 403} or any(
        marker in text
        for marker in ("unauthorized", "invalid api key", "forbidden", "permission denied")
    ):
        return "api_auth"
    if status_code == 402 or any(
        marker in text
        for marker in (
            "billing",
            "payment",
            "balance",
            "spend limit",
            "spending limit",
        )
    ):
        return "api_billing"
    if any(marker in text for marker in ("resource has been exhausted", "exhausted")):
        return "resource_exhausted"
    if status_code == 429 or "rate limit" in text or "too many requests" in text:
        return "api_rate_limit"
    if any(marker in text for marker in ("quota", "credit", "credits", "insufficient quota")):
        return "quota"
    return "operator_error"


def is_provider_operator_error(exc: BaseException) -> bool:
    """Check if an exception represents a provider operator (account-wide) error.

    Operator errors are usually auth/billing/quota issues that affect the whole account,
    not just one request or market.
    """
    exc_name = type(exc).__name__
    if exc_name in (
        "GeminiAuthError",
        "GeminiRateLimitError",
        "GeminiSessionExpiredError",
        "GeminiCaptchaError",
        "GeminiBrowserAuthError",
        "GeminiBrowserRateLimitError",
        "GrokAuthError",
        "GrokRateLimitError",
        "GrokSessionExpiredError",
        "GrokCaptchaError",
        "GrokBrowserAuthError",
        "GrokBrowserRateLimitError",
        "TwitterAuthError",
        "TwitterRateLimitError",
        "TwitterSessionExpiredError",
        "TwitterCaptchaError",
        "TwitterBrowserAuthError",
        "TwitterBrowserRateLimitError",
    ):
        return True

    status_code = _extract_status_code(exc)
    if status_code in {401, 402, 403, 429}:
        return True
    text = str(exc).lower()
    return any(marker in text for marker in _PROVIDER_OPERATOR_MARKERS)


def _extract_status_code(exc: BaseException) -> int | None:
    """Extract HTTP status code from exception."""
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None
