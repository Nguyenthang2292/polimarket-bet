from src.enrichment.exceptions import (
    ExtractionFailedError,
    GrokAPIError,
    GrokAuthError,
    GrokModelNotFoundError,
    GrokRateLimitError,
    GrokServerError,
    GrokTimeoutError,
)
from src.enrichment.gemini_text_client import GeminiTextClient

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

__all__ = [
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
    "SignalExtractor",
]
