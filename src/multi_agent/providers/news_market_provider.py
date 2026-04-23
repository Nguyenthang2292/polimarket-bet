from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Any

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket

from src.multi_agent.overlap_models import MarketCandidate

_logger = logging.getLogger(__name__)


@dataclass
class NewsMarketProviderConfig:
    top_n: int = 10
    fetch_limit: int = 50
    min_liquidity: float = 500.0
    liquidity_cap: float = 50_000.0
    horizon_cap_hours: float = 168.0
    weight_liquidity: float = 0.4
    weight_horizon: float = 0.3
    weight_uncertainty: float = 0.3


class NewsMarketProvider:
    SOURCE_AGENT = "news_reader"

    def __init__(
        self,
        gamma_client: PolymarketGammaClient,
        config: NewsMarketProviderConfig | None = None,
    ) -> None:
        self._gamma = gamma_client
        self._config = config or NewsMarketProviderConfig()

    async def get_candidates(self) -> list[MarketCandidate]:
        markets = await self._gamma.fetch_markets(
            active_only=True,
            order="endDate",
            limit=max(int(self._config.fetch_limit), 1),
        )
        # [Fix 1] single now reference shared across filter + score — avoids
        # time-skew when closes_at falls within the loop window
        now = datetime.now(timezone.utc)
        candidates: list[MarketCandidate] = []
        for market in markets:
            normalized = self._normalize_market(market, now)
            if normalized is None:
                continue
            score = self._score(normalized, now)
            candidates.append(
                MarketCandidate(
                    market_id=normalized.market_id,
                    source_agent=self.SOURCE_AGENT,
                    base_score=score,
                    yes_price=normalized.yes_price,
                    tags=self._extract_tags(normalized),
                    metadata={
                        "question": normalized.question,
                        "end_date": normalized.closes_at.isoformat(),
                    },
                )
            )
        candidates.sort(key=lambda item: item.base_score, reverse=True)
        # Intentionally unbounded — OverlapCoordinator needs the full scored pool
        # for diversity scoring. top_n cap is applied only in __call__().
        return candidates

    async def __call__(self) -> list[dict[str, Any]]:
        candidates = await self.get_candidates()
        top = candidates[: self._config.top_n]
        _logger.info("news_provider_candidates_passed=%s", len(top))  # [Fix 2]
        return [self._to_news_item(candidate) for candidate in top]

    def _score(self, market: RawMarket, now: datetime) -> float:
        cfg = self._config
        liquidity_component = min(market.liquidity / cfg.liquidity_cap, 1.0)

        hours_to_close = (market.closes_at - now).total_seconds() / 3600.0
        horizon_component = 1.0 - min(hours_to_close / cfg.horizon_cap_hours, 1.0)

        uncertainty_component = 1.0 - abs(market.yes_price - 0.5) * 2.0

        return (
            cfg.weight_liquidity * liquidity_component
            + cfg.weight_horizon * horizon_component
            + cfg.weight_uncertainty * uncertainty_component
        )

    def _normalize_market(self, market: RawMarket, now: datetime) -> RawMarket | None:
        # [Fix 1] receives now instead of calling datetime.now() independently
        closes_at = market.closes_at
        if closes_at.tzinfo is None:
            closes_at = closes_at.replace(tzinfo=timezone.utc)

        if closes_at <= now:
            return None
        if market.liquidity < self._config.min_liquidity:
            return None
        return RawMarket(
            market_id=market.market_id,
            condition_id=market.condition_id,
            question=market.question,
            yes_price=market.yes_price,
            liquidity=market.liquidity,
            volume=market.volume,
            closes_at=closes_at,
            token_yes=market.token_yes,
            token_no=market.token_no,
            no_price=market.no_price,
            best_bid=market.best_bid,
            best_ask=market.best_ask,
            tags=market.tags,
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
    def _to_news_item(candidate: MarketCandidate) -> dict[str, Any]:
        return {
            "id": candidate.market_id,
            "question": str(candidate.metadata.get("question", "")),
            "yes_price": float(candidate.yes_price if candidate.yes_price is not None else 0.0),
            "end_date": str(candidate.metadata.get("end_date", "")),
        }
