from __future__ import annotations

# Public API of the weighted_agents package.
# Only symbols actually used by IChingPanel and WeightedAgentsRunner are exported.
# Legacy SIG-era models (ManualSignalReport, ManualSizingAdvice, LiveBetCandidate,
# TimeCheckResult, parse_match_input) are intentionally excluded from the public API;
# they remain in models.py for backward-compat with any existing tests.

from src.iching.weighted_agents.aggregator import WeightedAggregator
from src.iching.weighted_agents.market_lookup import PolymarketMarketLookup
from src.iching.weighted_agents.models import (
    MarketLookupResult,
    MatchInput,
    SourceResult,
    WinnerPrediction,
)
from src.iching.weighted_agents.polymarket_link import (
    GAMMA_BASE,
    PolymarketLinkMarket,
    PolymarketLinkResolver,
    is_supported_polymarket_link,
)
from src.iching.weighted_agents.runner import WeightedAgentsRunner
from src.iching.weighted_agents.sources import (
    GeminiSignalSource,
    GrokSignalSource,
    SerpSignalSource,
)

__all__ = [
    "GAMMA_BASE",
    "GeminiSignalSource",
    "GrokSignalSource",
    "MarketLookupResult",
    "MatchInput",
    "PolymarketLinkMarket",
    "PolymarketLinkResolver",
    "PolymarketMarketLookup",
    "SerpSignalSource",
    "SourceResult",
    "WeightedAgentsRunner",
    "WeightedAggregator",
    "WinnerPrediction",
    "is_supported_polymarket_link",
]
