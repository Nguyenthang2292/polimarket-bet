from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Sequence

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.overlap_models import MarketCandidate

_logger = logging.getLogger(__name__)


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


@dataclass
class SniperSignalProviderConfig:
    fetch_limit: int = 1000
    min_gap: float = 0.20
    min_liquidity: float = 1_000.0
    min_volume: float = 5_000.0
    top_n: int = 10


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

    async def get_candidates(self, pool: Sequence[RawMarket] | None = None) -> list[MarketCandidate]:
        if pool is None:
            fetch_limit = max(int(self._config.fetch_limit), 1)
            _logger.info("market_scan_start agent=%s fetch_limit=%s", self.SOURCE_AGENT, fetch_limit)
            markets = await self._gamma.fetch_markets(
                active_only=True,
                limit=fetch_limit,
            )
        else:
            markets = list(pool)
            _logger.info(
                "market_scan_start agent=%s pool_size=%s mode=shared_pool",
                self.SOURCE_AGENT,
                len(markets),
            )
        all_candidates: list[MarketCandidate] = []
        for market in markets:
            skip_reason = self._filter_reason(market)
            if skip_reason:
                _logger.info(
                    "market_candidate_skip agent=%s market=%s reason=%s",
                    self.SOURCE_AGENT,
                    market.market_id,
                    skip_reason,
                )
                continue
            candidate = self._to_candidate(market)
            _logger.info(
                "market_candidate agent=%s market=%s yes_price=%.4f liquidity=%.2f score=%.4f",
                self.SOURCE_AGENT,
                market.market_id,
                market.yes_price,
                market.liquidity,
                candidate.base_score,
            )
            all_candidates.append(candidate)
        all_candidates.sort(key=lambda item: item.base_score, reverse=True)
        _logger.info(
            "market_scan_done agent=%s candidate_count=%s",
            self.SOURCE_AGENT,
            len(all_candidates),
        )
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

    def _filter_reason(self, market: RawMarket) -> str:
        cfg = self._config
        gap = abs(market.yes_price - 0.5)
        if market.liquidity < cfg.min_liquidity:
            return "low_liquidity"
        if market.volume < cfg.min_volume:
            return "low_volume"
        if gap <= cfg.min_gap:
            return "low_gap"
        return ""

    def _compute_confidence(self, yes_price: float) -> float:
        gap = abs(yes_price - 0.5)
        min_gap = self._config.min_gap
        if gap <= min_gap:
            return 0.0
        denom = 0.5 - min_gap
        if denom <= 0:
            return 1.0
        return max(0.0, min(1.0, (gap - min_gap) / denom))

    def _to_candidate(self, market: RawMarket) -> MarketCandidate:
        score = abs(market.yes_price - 0.5)
        normalized_score = _clamp(score / 0.5, 0.0, 1.0)
        direction = "YES" if market.yes_price > 0.5 else "NO"
        return MarketCandidate(
            market_id=market.market_id,
            source_agent=self.SOURCE_AGENT,
            base_score=normalized_score,
            yes_price=market.yes_price,
            tags=self._extract_tags(market),
            metadata={
                "raw_score": score,
                "direction": direction,
                "confidence": self._compute_confidence(market.yes_price),
                "size": 0.0,
                "yes_price": market.yes_price,
                "indicators": {},
                "question": market.question,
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
            "question": str(candidate.metadata.get("question", "")),
            "direction": str(candidate.metadata.get("direction", "YES")),
            "confidence": float(candidate.metadata.get("confidence", 0.0)),
            "size": float(candidate.metadata.get("size", 0.0)),
            "yes_price": float(candidate.yes_price if candidate.yes_price is not None else 0.0),
            "indicators": candidate.metadata.get("indicators", {}),
        }
