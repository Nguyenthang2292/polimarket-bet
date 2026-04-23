from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.overlap_models import MarketCandidate

_logger = logging.getLogger(__name__)  # [Fix 2] module-level, consistent with whale_data_provider


@dataclass
class SniperSignalProviderConfig:
    fetch_limit: int = 1000
    min_gap: float = 0.20          # raised from 0.15 — compensates for wider scope
    min_liquidity: float = 1_000.0
    min_volume: float = 5_000.0
    top_n: int = 10                # cap on number of candidates returned


class SniperSignalProvider:
    SOURCE_AGENT = "sniper"

    def __init__(
        self,
        *,
        gamma_client: PolymarketGammaClient,
        config: SniperSignalProviderConfig | None = None,
    ) -> None:
        self._gamma = gamma_client
        self._config = config or SniperSignalProviderConfig()

    async def get_candidates(self) -> list[MarketCandidate]:
        markets = await self._gamma.fetch_markets(
            active_only=True,
            limit=max(int(self._config.fetch_limit), 1),
        )
        all_candidates = [
            self._to_candidate(market)
            for market in markets
            if self._passes_filter(market)
        ]
        all_candidates.sort(key=lambda item: item.base_score, reverse=True)
        return all_candidates

    async def __call__(self) -> list[dict[str, Any]]:
        candidates = await self.get_candidates()
        top_n = max(int(self._config.top_n), 0)
        capped = candidates[:top_n]
        if len(candidates) > top_n:
            _logger.debug(
                "sniper_provider total_candidates=%s top_n=%s capped_to=%s",
                len(candidates),
                top_n,
                len(capped),
            )
        _logger.info("sniper_provider_candidates_passed=%s", len(candidates))
        return [self._to_signal(candidate) for candidate in capped]

    def _passes_filter(self, market: RawMarket) -> bool:
        cfg = self._config
        gap = abs(market.yes_price - 0.5)
        return (
            market.liquidity >= cfg.min_liquidity
            and market.volume >= cfg.min_volume
            and gap > cfg.min_gap
        )

    def _compute_confidence(self, yes_price: float) -> float:
        gap = abs(yes_price - 0.5)
        min_gap = self._config.min_gap
        if gap <= min_gap:
            return 0.0
        denom = 0.5 - min_gap
        if denom <= 0:
            return 1.0
        return max(0.0, min(1.0, (gap - min_gap) / denom))  # [Fix 3] single-line clamp

    def _to_candidate(self, market: RawMarket) -> MarketCandidate:
        score = abs(market.yes_price - 0.5)
        direction = "YES" if market.yes_price > 0.5 else "NO"
        return MarketCandidate(
            market_id=market.market_id,
            source_agent=self.SOURCE_AGENT,
            base_score=score,
            yes_price=market.yes_price,
            tags=self._extract_tags(market),
            metadata={
                "direction": direction,
                "confidence": self._compute_confidence(market.yes_price),
                "size": 0.0,
                "yes_price": market.yes_price,
                "indicators": {},
                "question": market.question,   # [Fix 1] included for consistency + future use
            },
        )

    @staticmethod
    def _extract_tags(market: RawMarket) -> frozenset[str]:
        words = {
            part.strip().lower()
            for part in market.question.replace("?", " ").replace(",", " ").split()
            if part.strip()
        }
        return frozenset(set(market.tags).union(words))

    @staticmethod
    def _to_signal(candidate: MarketCandidate) -> dict[str, Any]:
        return {
            "market_id": candidate.market_id,
            "question": str(candidate.metadata.get("question", "")),  # [Fix 1] propagate question
            "direction": str(candidate.metadata.get("direction", "YES")),
            "confidence": float(candidate.metadata.get("confidence", 0.0)),
            "size": float(candidate.metadata.get("size", 0.0)),
            "yes_price": float(candidate.yes_price if candidate.yes_price is not None else 0.0),
            "indicators": candidate.metadata.get("indicators", {}),
        }
