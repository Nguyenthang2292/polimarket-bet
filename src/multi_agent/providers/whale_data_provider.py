from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket
from src.multi_agent.overlap_models import MarketCandidate
from src.wallet_copy.repository import WalletCopyRepository

_logger = logging.getLogger(__name__)


@dataclass
class WhaleDataProviderConfig:
    within_minutes: int = 15
    min_wallet_score: float = 60.0
    market_cache_ttl_seconds: int = 600


@dataclass
class _CachedMarket:
    raw: RawMarket
    fetched_at: datetime


def _dominant_side(sides: dict[str, set[str]]) -> tuple[str, set[str]]:
    yes_wallets = sides.get("YES", set())
    no_wallets = sides.get("NO", set())
    if len(yes_wallets) >= len(no_wallets):
        return "YES", yes_wallets
    return "NO", no_wallets


class WhaleDataProvider:
    SOURCE_AGENT = "whale_hunter"

    def __init__(
        self,
        *,
        repository: WalletCopyRepository,
        gamma_client: PolymarketGammaClient,
        config: WhaleDataProviderConfig | None = None,
    ) -> None:
        self._repo = repository
        self._gamma = gamma_client
        self._config = config or WhaleDataProviderConfig()
        self._market_cache: dict[str, _CachedMarket] = {}

    async def get_candidates(self) -> list[MarketCandidate]:
        profiles = self._repo.list_all_wallet_profiles()
        whale_profiles = [p for p in profiles if p.score >= self._config.min_wallet_score]
        if not whale_profiles:
            return []

        activity: dict[str, dict[str, set[str]]] = {}
        for profile in whale_profiles:
            try:
                trades = self._repo.get_recent_trades_for_wallet(
                    profile.address,
                    within_minutes=self._config.within_minutes,
                )
            except Exception:
                _logger.warning(
                    "failed to fetch trades for wallet %s", profile.address, exc_info=True
                )
                continue
            for trade in trades:
                if trade.side not in {"YES", "NO"}:
                    continue
                market_activity = activity.setdefault(trade.market_id, {"YES": set(), "NO": set()})
                market_activity[trade.side].add(profile.address)

        if not activity:
            return []

        market_ids = list(activity.keys())
        raw_results = await asyncio.gather(
            *[self._fetch_market_cached(mid) for mid in market_ids],
            return_exceptions=True,
        )

        rows: list[MarketCandidate] = []
        for market_id, result in zip(market_ids, raw_results):
            if isinstance(result, BaseException) or result is None:
                continue
            raw_market: RawMarket = result
            sides = activity[market_id]
            dominant_side, dominant_wallets = _dominant_side(sides)
            dominant_count = len(dominant_wallets)
            total_count = len(sides.get("YES", set())) + len(sides.get("NO", set()))
            rows.append(
                MarketCandidate(
                    market_id=market_id,
                    source_agent=self.SOURCE_AGENT,
                    base_score=float(dominant_count),
                    yes_price=raw_market.yes_price,
                    tags=self._extract_tags(raw_market),
                    metadata={
                        "question": raw_market.question,
                        "whale_count": dominant_count,
                        "dominant_whale_count": dominant_count,
                        "total_whale_count": total_count,
                        "dominant_side": dominant_side,
                    },
                )
            )

        return rows

    async def __call__(self) -> list[dict[str, Any]]:
        candidates = await self.get_candidates()
        return [
            {
                "market_id": candidate.market_id,
                "question": str(candidate.metadata.get("question", "")),
                "whale_count": int(candidate.metadata.get("whale_count", 0)),
                "dominant_whale_count": int(candidate.metadata.get("dominant_whale_count", 0)),
                "total_whale_count": int(candidate.metadata.get("total_whale_count", 0)),
                "yes_price": float(candidate.yes_price if candidate.yes_price is not None else 0.0),
                "dominant_side": str(candidate.metadata.get("dominant_side", "YES")),
            }
            for candidate in candidates
        ]

    async def _fetch_market_cached(self, market_id: str) -> RawMarket | None:
        now = datetime.now(timezone.utc)
        self._evict_stale_cache(now)
        cached = self._market_cache.get(market_id)
        if cached is not None:
            age = (now - cached.fetched_at).total_seconds()
            if age < self._config.market_cache_ttl_seconds:
                return cached.raw

        raw = await self._gamma.fetch_market_by_id(market_id)
        if raw is not None:
            self._market_cache[market_id] = _CachedMarket(raw=raw, fetched_at=now)
        return raw

    def _evict_stale_cache(self, now: datetime) -> None:
        stale_keys = [
            key
            for key, entry in self._market_cache.items()
            if (now - entry.fetched_at).total_seconds() >= self._config.market_cache_ttl_seconds
        ]
        for key in stale_keys:
            del self._market_cache[key]

    @staticmethod
    def _extract_tags(market: RawMarket) -> frozenset[str]:
        words = {
            part.strip().lower()
            for part in market.question.replace("?", " ").replace(",", " ").split()
            if part.strip()
        }
        return frozenset(set(market.tags).union(words))
