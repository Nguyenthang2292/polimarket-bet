"""Tests for provider circuit breaker."""

from __future__ import annotations

import time
import pytest

from src.enrichment.exceptions import (
    GeminiAuthError,
    GeminiBrowserAuthError,
    GeminiBrowserRateLimitError,
    GeminiCaptchaError,
    GeminiRateLimitError,
    GeminiSessionExpiredError,
    GrokBrowserAuthError,
    GrokBrowserRateLimitError,
    GrokCaptchaError,
    GrokSessionExpiredError,
)
from src.enrichment.provider_circuit import (
    AllProvidersCircuitOpenError,
    ProviderCircuitBreaker,
    ProviderCircuitOpenError,
    classify_provider_operator_reason,
    is_provider_operator_error,
)


class TestProviderCircuitBreaker:
    """Test circuit breaker state machine."""

    def test_init_closed(self) -> None:
        """Circuit is closed on init."""
        breaker = ProviderCircuitBreaker()
        assert breaker.get("grok") is None
        assert breaker.get("gemini") is None
        assert not breaker.is_open("grok")
        assert not breaker.is_open("gemini")

    def test_open_operator_error(self) -> None:
        """Opening circuit on operator error."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=1.0)
        state = breaker.open("grok", kind="operator", reason="quota")
        assert state is not None
        assert state.provider == "grok"
        assert state.kind == "operator"
        assert state.reason == "quota"
        assert breaker.is_open("grok")

    def test_get_returns_none_after_ttl(self) -> None:
        """Circuit closes after TTL expires."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=0.1)
        breaker.open("grok", kind="operator", reason="quota")
        assert breaker.is_open("grok")
        time.sleep(0.15)
        assert not breaker.is_open("grok")
        assert breaker.get("grok") is None

    def test_retry_after_sec(self) -> None:
        """Retry countdown works."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=1.0)
        breaker.open("grok", kind="operator", reason="quota")
        retry_sec = breaker.retry_after_sec("grok")
        assert retry_sec is not None
        assert 0.9 < retry_sec <= 1.0

    def test_retry_after_sec_closed(self) -> None:
        """Retry after returns None when closed."""
        breaker = ProviderCircuitBreaker()
        assert breaker.retry_after_sec("grok") is None

    def test_disabled_circuit(self) -> None:
        """Circuit disabled when TTL is 0."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=0.0)
        state = breaker.open("grok", kind="operator", reason="quota")
        assert state is None
        assert not breaker.is_open("grok")

    def test_multiple_providers(self) -> None:
        """Multiple providers can have independent circuits."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=1.0)
        breaker.open("grok", kind="operator", reason="quota")
        assert breaker.is_open("grok")
        assert not breaker.is_open("gemini")

        breaker.open("gemini", kind="operator", reason="auth")
        assert breaker.is_open("grok")
        assert breaker.is_open("gemini")

    def test_overwrite_state(self) -> None:
        """Opening circuit overwrites existing state."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=100.0)
        state1 = breaker.open("grok", kind="operator", reason="quota")
        assert state1.reason == "quota"

        state2 = breaker.open("grok", kind="operator", reason="auth")
        assert state2.reason == "auth"
        assert state2.opened_at >= state1.opened_at

    def test_reset_one_provider(self) -> None:
        breaker = ProviderCircuitBreaker(operator_ttl_sec=100.0)
        breaker.open("grok", kind="operator", reason="quota")
        breaker.open("gemini", kind="operator", reason="billing")

        removed = breaker.reset("grok")

        assert set(removed) == {"grok"}
        assert not breaker.is_open("grok")
        assert breaker.is_open("gemini")

    def test_reset_all_providers(self) -> None:
        breaker = ProviderCircuitBreaker(operator_ttl_sec=100.0)
        breaker.open("grok", kind="operator", reason="quota")
        breaker.open("gemini", kind="operator", reason="billing")

        removed = breaker.reset()

        assert set(removed) == {"grok", "gemini"}
        assert not breaker.is_open("grok")
        assert not breaker.is_open("gemini")


class TestOperatorErrorClassification:
    """Test operator error detection."""

    def test_classify_auth_error(self) -> None:
        """Classify auth errors."""
        exc = Exception("unauthorized")
        assert classify_provider_operator_reason(exc) == "api_auth"

    def test_classify_billing_error(self) -> None:
        """Classify billing errors."""
        exc = Exception("billing quota exceeded")
        assert classify_provider_operator_reason(exc) == "api_billing"

    def test_classify_quota_error(self) -> None:
        """Classify quota errors."""
        exc = Exception("insufficient quota")
        assert classify_provider_operator_reason(exc) == "quota"

    def test_classify_rate_limit_error(self) -> None:
        """Classify rate limit errors."""
        exc = Exception("rate limit exceeded")
        assert classify_provider_operator_reason(exc) == "api_rate_limit"

    def test_classify_api_exception_types(self) -> None:
        assert classify_provider_operator_reason(GeminiAuthError("bad key")) == "api_auth"
        assert classify_provider_operator_reason(GeminiRateLimitError("slow down")) == "api_rate_limit"

    @pytest.mark.parametrize(
        ("exc", "reason"),
        [
            (GeminiBrowserAuthError("login required"), "web_auth"),
            (GrokBrowserAuthError("login required"), "web_auth"),
            (GeminiBrowserRateLimitError("daily limit"), "web_rate_limit"),
            (GrokBrowserRateLimitError("daily limit"), "web_rate_limit"),
            (GeminiSessionExpiredError("session expired"), "web_session_expired"),
            (GrokSessionExpiredError("session expired"), "web_session_expired"),
            (GeminiCaptchaError("captcha required"), "web_captcha"),
            (GrokCaptchaError("captcha required"), "web_captcha"),
        ],
    )
    def test_classify_browser_exception_types(self, exc: Exception, reason: str) -> None:
        assert is_provider_operator_error(exc)
        assert classify_provider_operator_reason(exc) == reason

    def test_classify_resource_exhausted_error(self) -> None:
        """Classify resource exhausted errors."""
        exc = Exception("resource has been exhausted")
        assert classify_provider_operator_reason(exc) == "resource_exhausted"

    def test_is_operator_error_auth(self) -> None:
        """Detect auth errors."""
        exc = Exception("invalid api key")
        assert is_provider_operator_error(exc)

    def test_is_operator_error_billing(self) -> None:
        """Detect billing errors."""
        exc = Exception("spending limit exceeded")
        assert is_provider_operator_error(exc)

    def test_is_operator_error_quota(self) -> None:
        """Detect quota errors."""
        exc = Exception("quota exhausted")
        assert is_provider_operator_error(exc)

    def test_is_not_transient_error(self) -> None:
        """Not classify transient errors as operator."""
        exc = Exception("timeout")
        assert not is_provider_operator_error(exc)

    def test_classify_http_402_as_billing(self) -> None:
        class _E(Exception):
            status_code = 402

        assert classify_provider_operator_reason(_E("payment required")) == "api_billing"

    def test_classify_http_429_as_rate_limit(self) -> None:
        class _E(Exception):
            status_code = 429

        assert classify_provider_operator_reason(_E("Too Many Requests")) == "api_rate_limit"


class TestProviderCircuitOpenError:
    """Test circuit open exceptions."""

    def test_provider_circuit_open_error(self) -> None:
        """Provider circuit open error message."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=1.0)
        state = breaker.open("grok", kind="operator", reason="quota")
        assert state is not None

        exc = ProviderCircuitOpenError("grok", state)
        assert exc.provider == "grok"
        assert exc.state == state
        assert "grok" in str(exc)
        assert "quota" in str(exc)

    def test_all_providers_circuit_open_error(self) -> None:
        """All providers circuit open error message."""
        breaker = ProviderCircuitBreaker(operator_ttl_sec=1.0)
        grok_state = breaker.open("grok", kind="operator", reason="quota")
        gemini_state = breaker.open("gemini", kind="operator", reason="auth")
        assert grok_state is not None
        assert gemini_state is not None

        states = {"grok": grok_state, "gemini": gemini_state}
        exc = AllProvidersCircuitOpenError(states)
        assert exc.states == states
        assert "all provider circuits open" in str(exc)
        assert "grok" in str(exc)
        assert "gemini" in str(exc)
        assert "quota" in str(exc)
        assert "auth" in str(exc)
