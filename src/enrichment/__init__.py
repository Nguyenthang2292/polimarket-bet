from src.enrichment.exceptions import (
    DataGatheringError,
    ExtractionFailedError,
    GrokAPIError,
    GrokAuthError,
    GrokModelNotFoundError,
    GrokRateLimitError,
    GrokServerError,
    GrokTimeoutError,
    SerpAPIAuthError,
    SerpAPIError,
    SerpAPIQuotaError,
)
from src.enrichment.gemini_text_client import GeminiTextClient

try:
    from src.enrichment.data_gatherer import DataGatherer, GatheredData
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    DataGatherer = None
    GatheredData = None

try:
    from src.enrichment.grok_client import GrokClient
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    GrokClient = None

try:
    from src.enrichment.prompt_builder import MarketPromptBuilder
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    MarketPromptBuilder = None

try:
    from src.enrichment.signal_extractor import ExtractedSignal, SignalExtractor
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    ExtractedSignal = None
    SignalExtractor = None

try:
    from src.enrichment.enrichment_service import EnrichmentService
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    EnrichmentService = None

try:
    from src.enrichment.pytrends_adapter import PyTrendsAdapter, TrendContext
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    PyTrendsAdapter = None
    TrendContext = None

try:
    from src.enrichment.serp_client import SerpApiClient, SerpResult
except Exception:  # pragma: no cover - optional dependency for lightweight imports
    SerpApiClient = None
    SerpResult = None

__all__ = [
    "DataGatherer",
    "DataGatheringError",
    "GatheredData",
    "EnrichmentService",
    "ExtractedSignal",
    "ExtractionFailedError",
    "GeminiTextClient",
    "GrokAPIError",
    "GrokAuthError",
    "GrokClient",
    "GrokModelNotFoundError",
    "GrokRateLimitError",
    "GrokServerError",
    "GrokTimeoutError",
    "MarketPromptBuilder",
    "PyTrendsAdapter",
    "SerpAPIAuthError",
    "SerpAPIError",
    "SerpAPIQuotaError",
    "SerpApiClient",
    "SerpResult",
    "SignalExtractor",
    "TrendContext",
]
