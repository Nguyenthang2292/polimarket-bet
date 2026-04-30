class GrokAPIError(Exception):
    """Base class for Grok/xAI API failures."""


class GrokAuthError(GrokAPIError):
    """Raised when API credentials are invalid or unauthorized."""


class GrokModelNotFoundError(GrokAPIError):
    """Raised when the requested Grok model does not exist."""


class GrokRateLimitError(GrokAPIError):
    """Raised when Grok API returns a rate-limit response."""


class GrokTimeoutError(GrokAPIError):
    """Raised when Grok API request times out after retries."""


class GrokServerError(GrokAPIError):
    """Raised when Grok API returns repeated 5xx failures."""


class ExtractionFailedError(Exception):
    """Raised when Gemini synthesis or extraction steps fail."""


class SerpAPIError(Exception):
    """Base class for SerpAPI failures."""


class SerpAPIQuotaError(SerpAPIError):
    """Raised when SerpAPI quota is exhausted or request is rate limited."""


class SerpAPIAuthError(SerpAPIError):
    """Raised when SerpAPI credentials are invalid or unauthorized."""


class GeminiAPIError(Exception):
    """Base class for Gemini provider failures not already represented by the SDK."""


class GeminiAuthError(GeminiAPIError):
    """Raised when Gemini web/API credentials or session are invalid."""


class GeminiRateLimitError(GeminiAPIError):
    """Raised when Gemini web/API usage is rate limited."""


class GeminiBrowserError(GeminiAPIError):
    """Raised for non-operator browser automation failures."""


class GeminiBrowserAuthError(GeminiAuthError):
    """Raised when Gemini browser auth fails outside session-expired/CAPTCHA cases."""


class GeminiBrowserRateLimitError(GeminiRateLimitError):
    """Raised when Gemini browser usage is rate limited."""


class GeminiSessionExpiredError(GeminiBrowserAuthError):
    """Raised when the Gemini browser session is missing/expired."""


class GeminiCaptchaError(GeminiBrowserAuthError):
    """Raised when Gemini presents a CAPTCHA or bot challenge."""


class GrokBrowserError(GrokAPIError):
    """Raised for non-operator Grok browser automation failures."""


class GrokBrowserAuthError(GrokAuthError):
    """Raised when Grok browser auth fails outside session-expired/CAPTCHA cases."""


class GrokBrowserRateLimitError(GrokRateLimitError):
    """Raised when Grok browser usage is rate limited."""


class GrokSessionExpiredError(GrokBrowserAuthError):
    """Raised when the Grok browser session is missing/expired."""


class GrokCaptchaError(GrokBrowserAuthError):
    """Raised when Grok presents a CAPTCHA or bot challenge."""


class DataGatheringError(Exception):
    """Raised when all enrichment data sources fail."""
