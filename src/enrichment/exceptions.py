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


class DataGatheringError(Exception):
    """Raised when all enrichment data sources fail."""
