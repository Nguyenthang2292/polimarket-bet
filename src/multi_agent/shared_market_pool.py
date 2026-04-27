from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Sequence

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket

from .models import SharedPoolConfig


class SharedMarketPool:
    def __init__(
        self,
        *,
        gamma_client: PolymarketGammaClient,
        config: SharedPoolConfig,
    ) -> None:
        self._gamma = gamma_client
        self._config = config
        self._lock = asyncio.Lock()
        self._markets: tuple[RawMarket, ...] = ()
        self._last_refresh_at: datetime | None = None
        self._last_error: str | None = None
        self._last_refresh_elapsed_ms: float = 0.0
        self._logger = logging.getLogger("multi_agent.shared_market_pool")

    def is_stale(self) -> bool:
        if not self._config.enabled:
            return True
        if self._last_refresh_at is None:
            return True
        age = (datetime.now(timezone.utc) - self._last_refresh_at).total_seconds()
        return age >= max(float(self._config.staleness_seconds), 1.0)

    def snapshot(self) -> dict[str, object]:
        age_seconds: float | None = None
        if self._last_refresh_at is not None:
            age_seconds = max(
                (datetime.now(timezone.utc) - self._last_refresh_at).total_seconds(),
                0.0,
            )
        return {
            "enabled": bool(self._config.enabled),
            "count": len(self._markets),
            "age_seconds": age_seconds,
            "last_error": self._last_error,
            "last_refresh_elapsed_ms": self._last_refresh_elapsed_ms,
        }

    async def get_markets(self, *, force_refresh: bool = False) -> list[RawMarket]:
        if not self._config.enabled:
            return []
        if not force_refresh and not self.is_stale():
            age_seconds = (
                (datetime.now(timezone.utc) - self._last_refresh_at).total_seconds()
                if self._last_refresh_at is not None
                else 0.0
            )
            self._logger.info(
                "shared_pool_cache_hit count=%s age_seconds=%.1f",
                len(self._markets),
                max(age_seconds, 0.0),
            )
            return list(self._markets)

        async with self._lock:
            # Double-check after acquiring lock to avoid duplicate refresh.
            if not force_refresh and not self.is_stale():
                age_seconds = (
                    (datetime.now(timezone.utc) - self._last_refresh_at).total_seconds()
                    if self._last_refresh_at is not None
                    else 0.0
                )
                self._logger.info(
                    "shared_pool_cache_hit count=%s age_seconds=%.1f",
                    len(self._markets),
                    max(age_seconds, 0.0),
                )
                return list(self._markets)
            await self._refresh()
            return list(self._markets)

    async def _refresh(self) -> None:
        started = datetime.now(timezone.utc)
        fetch_limit = max(int(self._config.fetch_limit), 1)
        order = str(self._config.order).strip() or "endDate"
        min_liquidity = max(float(self._config.min_liquidity), 0.0)
        timeout_seconds = max(float(self._config.timeout_seconds), 1.0)
        self._logger.info(
            "shared_pool_fetch_start limit=%s order=%s min_liquidity=%.1f timeout=%.1fs",
            fetch_limit,
            order,
            min_liquidity,
            timeout_seconds,
        )
        raw_markets: Sequence[RawMarket] = ()
        try:
            raw_markets = await asyncio.wait_for(
                self._gamma.fetch_markets(
                    active_only=True,
                    order=order,
                    limit=fetch_limit,
                ),
                timeout=timeout_seconds,
            )
        except Exception as exc:
            self._last_error = str(exc)
            self._last_refresh_elapsed_ms = max(
                (datetime.now(timezone.utc) - started).total_seconds() * 1000.0,
                0.0,
            )
            self._logger.warning(
                "shared_pool_fetch_failed error=%s had_cached=%s",
                exc,
                bool(self._markets),
            )
            return

        now = datetime.now(timezone.utc)
        filtered: list[RawMarket] = []
        for market in raw_markets:
            closes_at = market.closes_at
            if closes_at.tzinfo is None:
                closes_at = closes_at.replace(tzinfo=timezone.utc)
            if closes_at <= now:
                continue
            if float(market.liquidity) < min_liquidity:
                continue
            yes_price = float(market.yes_price)
            if not (0.0 < yes_price < 1.0):
                continue
            if not str(market.token_yes or "").strip():
                continue
            filtered.append(
                RawMarket(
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
            )
        self._markets = tuple(filtered)
        self._last_refresh_at = now
        self._last_error = None
        self._last_refresh_elapsed_ms = max(
            (now - started).total_seconds() * 1000.0,
            0.0,
        )
        self._logger.info(
            "shared_pool_fetch_done raw_count=%s filtered_count=%s elapsed_ms=%.1f",
            len(raw_markets),
            len(filtered),
            self._last_refresh_elapsed_ms,
        )
