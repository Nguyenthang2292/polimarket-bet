from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Sequence

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.overlap_models import MarketCandidate

_logger = logging.getLogger(__name__)


@dataclass
class ArbitrageSignalProviderConfig:
    p1_weight: float = 0.6
    p2_weight: float = 0.4
    p1_norm: float = 0.05
    p2_norm: float = 0.10
    fetch_limit: int = 50
    min_spread_pct: float = 0.02
    min_liquidity: float = 1_000.0
    top_n: int = 1


class ArbitrageSignalProvider:
    SOURCE_AGENT = "arbitrage"

    def __init__(
        self,
        *,
        gamma_client: PolymarketGammaClient,
        config: ArbitrageSignalProviderConfig | None = None,
    ) -> None:
        self._gamma = gamma_client
        self._config = config or ArbitrageSignalProviderConfig()
        if (self._config.p1_weight + self._config.p2_weight) <= 0.0:
            raise ValueError("ArbitrageSignalProvider requires at least one non-zero weight.")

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
        candidates: list[MarketCandidate] = []
        for market in markets:
            if market.liquidity < self._config.min_liquidity:
                _logger.info(
                    "market_candidate_skip agent=%s market=%s reason=low_liquidity",
                    self.SOURCE_AGENT,
                    market.market_id,
                )
                continue
            score = self._composite_score(market)
            if score < self._config.min_spread_pct:
                _logger.info(
                    "market_candidate_skip agent=%s market=%s reason=low_spread",
                    self.SOURCE_AGENT,
                    market.market_id,
                )
                continue
            _logger.info(
                "market_candidate agent=%s market=%s yes_price=%.4f liquidity=%.2f score=%.4f",
                self.SOURCE_AGENT,
                market.market_id,
                market.yes_price,
                market.liquidity,
                score,
            )
            candidates.append(
                MarketCandidate(
                    market_id=market.market_id,
                    source_agent=self.SOURCE_AGENT,
                    base_score=_clamp(score, 0.0, 1.0),
                    yes_price=market.yes_price,
                    tags=self._extract_tags(market),
                    metadata={
                        "question": market.question,
                        "direction": self._infer_direction(market),
                        "confidence": score,
                        "size": 0.0,
                        "spread_pct": score,
                    },
                )
            )

        candidates.sort(key=lambda item: item.base_score, reverse=True)
        _logger.info("market_scan_done agent=%s candidate_count=%s", self.SOURCE_AGENT, len(candidates))
        return candidates

    async def __call__(self) -> dict[str, Any] | None:
        candidates = await self.get_candidates()

        if not candidates:
            _logger.info("arbitrage_provider no_candidates")
            return None

        top_n = max(int(self._config.top_n), 1)
        best = candidates[:top_n][0]

        _logger.info(
            "arbitrage_provider_signal_emitted market_id=%s score=%.4f direction=%s",
            best.market_id,
            best.base_score,
            best.metadata.get("direction", "YES"),
        )
        return self._to_signal(best)

    def _composite_score(self, market: RawMarket) -> float:
        p1_score = self._p1_score(market)
        p2_score = self._p2_score(market)
        total_weight = self._config.p1_weight + self._config.p2_weight
        if total_weight <= 0.0:
            return 0.0
        weighted = (self._config.p1_weight * p1_score) + (self._config.p2_weight * p2_score)
        return _clamp(weighted / total_weight, 0.0, 1.0)

    def _p1_score(self, market: RawMarket) -> float:
        spread = abs(market.yes_price + market.no_price - 1.0)
        if self._config.p1_norm <= 0.0:
            return 1.0 if spread > 0.0 else 0.0
        return _clamp(spread / self._config.p1_norm, 0.0, 1.0)

    def _p2_score(self, market: RawMarket) -> float:
        spread = max(market.best_ask - market.best_bid, 0.0)
        if spread <= 0.0:
            return 0.0
        if self._config.p2_norm <= 0.0:
            return 1.0
        return _clamp(spread / self._config.p2_norm, 0.0, 1.0)

    @staticmethod
    def _infer_direction(market: RawMarket) -> str:
        implied_yes = 1.0 - market.no_price
        if market.yes_price < implied_yes:
            return "YES"
        if market.yes_price > implied_yes:
            return "NO"
        return "YES" if market.yes_price < 0.5 else "NO"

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
            "direction": str(candidate.metadata.get("direction", "YES")),
            "confidence": float(candidate.metadata.get("confidence", candidate.base_score)),
            "size": float(candidate.metadata.get("size", 0.0)),
            "spread_pct": float(candidate.metadata.get("spread_pct", candidate.base_score)),
        }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
