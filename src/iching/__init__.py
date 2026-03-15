"""I Ching module exports."""

from __future__ import annotations

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.core.hexagram import analyze_line, generate_ns_string, group_string, prepare_hexagram
from src.iching.utils.helpers import ensure_utf8_stdout, get_font

# Optional imports to keep package importable without legacy Selenium stack.
try:
    from src.iching.core.dom_parser import IChingDomParser
except Exception:  # pragma: no cover - optional dependency
    IChingDomParser = None

try:
    from src.iching.core.playwright_automation import PlaywrightIChingClient
except Exception:  # pragma: no cover - optional dependency
    PlaywrightIChingClient = None

try:
    from src.iching.core.image_generator import create_hexagram_image
except Exception:  # pragma: no cover - optional dependency
    create_hexagram_image = None

try:
    from src.iching.core.result_extractor import IChingResultExtractor
except Exception:  # pragma: no cover - optional dependency
    IChingResultExtractor = None

try:
    from src.iching.core.web_automation import fill_web_form
except Exception:  # pragma: no cover - optional dependency
    fill_web_form = None


__all__ = [
    "generate_ns_string",
    "group_string",
    "analyze_line",
    "prepare_hexagram",
    "create_hexagram_image",
    "fill_web_form",
    "IChingResult",
    "HaoInfo",
    "IChingResultExtractor",
    "IChingDomParser",
    "PlaywrightIChingClient",
    "ensure_utf8_stdout",
    "get_font",
]
