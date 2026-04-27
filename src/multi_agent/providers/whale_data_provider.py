from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Sequence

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


@dataclass
class _CachedSignal:
    payload: dict[str, Any]
    seen_at: datetime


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
        self._signal_cache: dict[str, _CachedSignal] = {}

    async def get_candidates(self, pool: Sequence[RawMarket] | None = None) -> list[MarketCandidate]:
        _ = pool
        _logger.info(
            "market_scan_start agent=%s within_minutes=%s min_wallet_score=%.1f",
            self.SOURCE_AGENT,
            self._config.within_minutes,
            self._config.min_wallet_score,
        )
        profiles_started = perf_counter()
        _logger.info("whale_repo_profile_fetch_start agent=%s", self.SOURCE_AGENT)
        profiles = await asyncio.to_thread(self._repo.list_all_wallet_profiles)
        _logger.info(
            "whale_repo_profile_fetch_done count=%s elapsed_ms=%.1f",
            len(profiles),
            max((perf_counter() - profiles_started) * 1000.0, 0.0),
        )
        whale_profiles = [p for p in profiles if p.score >= self._config.min_wallet_score]
        if not whale_profiles:
            _logger.info(
                "market_scan_done agent=%s candidate_count=0 reason=no_profiles",
                self.SOURCE_AGENT,
            )
            return []

        activity: dict[str, dict[str, set[str]]] = {}
        for profile in whale_profiles:
            try:
                trades = await asyncio.to_thread(
                    self._repo.get_recent_trades_for_wallet,
                    profile.address,
                    within_minutes=self._config.within_minutes,
                )
            except Exception:
                _logger.warning(
                    "market_candidate_skip agent=%s market=? reason=wallet_trade_fetch_failed wallet=%s",
                    self.SOURCE_AGENT,
                    profile.address,
                    exc_info=True,
                )
                continue
            for trade in trades:
                if trade.side not in {"YES", "NO"}:
                    continue
                market_activity = activity.setdefault(trade.market_id, {"YES": set(), "NO": set()})
                market_activity[trade.side].add(profile.address)

        if not activity:
            _logger.info(
                "market_scan_done agent=%s candidate_count=0 reason=no_recent_activity",
                self.SOURCE_AGENT,
            )
            return []

        market_ids = list(activity.keys())
        raw_results = await asyncio.gather(
            *[self._fetch_market_cached(mid) for mid in market_ids],
            return_exceptions=True,
        )

        rows: list[MarketCandidate] = []
        for market_id, result in zip(market_ids, raw_results):
            if isinstance(result, BaseException) or result is None:
                _logger.info(
                    "market_candidate_skip agent=%s market=%s reason=market_not_found",
                    self.SOURCE_AGENT,
                    market_id,
                )
                continue
            raw_market: RawMarket = result
            sides = activity[market_id]
            dominant_side, dominant_wallets = _dominant_side(sides)
            dominant_count = len(dominant_wallets)
            total_count = len(sides.get("YES", set())) + len(sides.get("NO", set()))
            score = self._normalized_score(dominant_count, total_count)
            _logger.info(
                "market_candidate agent=%s market=%s yes_price=%.4f liquidity=%.2f score=%.4f",
                self.SOURCE_AGENT,
                market_id,
                raw_market.yes_price,
                raw_market.liquidity,
                score,
            )
            signal_payload = {
                "market_id": market_id,
                "question": raw_market.question,
                "yes_price": raw_market.yes_price,
                "whale_count": dominant_count,
                "dominant_whale_count": dominant_count,
                "total_whale_count": total_count,
                "dominant_side": dominant_side,
                "direction": dominant_side,
                "confidence": score,
                "size": 0.0,
            }
            self._signal_cache[market_id] = _CachedSignal(
                payload=dict(signal_payload),
                seen_at=datetime.now(timezone.utc),
            )
            rows.append(
                MarketCandidate(
                    market_id=market_id,
                    source_agent=self.SOURCE_AGENT,
                    base_score=score,
                    yes_price=raw_market.yes_price,
                    tags=self._extract_tags(raw_market),
                    metadata={
                        **signal_payload,
                        "raw_score": float(dominant_count),
                    },
                )
            )

        _logger.info("market_scan_done agent=%s candidate_count=%s", self.SOURCE_AGENT, len(rows))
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

    async def get_market_snapshot(
        self,
        market_id: str,
        *,
        cache_window_seconds: int = 600,
        pull_timeout_seconds: float = 3.0,
    ) -> dict[str, Any] | None:
        target = str(market_id).strip()
        if not target:
            return None
        now = datetime.now(timezone.utc)
        self._evict_signal_cache(now, cache_window_seconds=max(int(cache_window_seconds), 1))
        cached = self._signal_cache.get(target)
        if cached is not None:
            return dict(cached.payload)
        try:
            payload = await asyncio.wait_for(
                self._pull_market_snapshot(target),
                timeout=max(float(pull_timeout_seconds), 0.1),
            )
        except asyncio.TimeoutError:
            _logger.warning(
                "whale_market_lookup_timeout market=%s timeout=%.1fs",
                target,
                max(float(pull_timeout_seconds), 0.1),
            )
            return None
        except Exception:
            _logger.warning("whale_market_lookup_failed market=%s", target, exc_info=True)
            return None
        if payload is None:
            return None
        self._signal_cache[target] = _CachedSignal(payload=dict(payload), seen_at=now)
        return payload

    async def _pull_market_snapshot(self, market_id: str) -> dict[str, Any] | None:
        profiles = await asyncio.to_thread(self._repo.list_all_wallet_profiles)
        whale_profiles = [p for p in profiles if p.score >= self._config.min_wallet_score]
        if not whale_profiles:
            return None

        sides: dict[str, set[str]] = {"YES": set(), "NO": set()}
        for profile in whale_profiles:
            try:
                trades = await asyncio.to_thread(
                    self._repo.get_recent_trades_for_wallet,
                    profile.address,
                    within_minutes=self._config.within_minutes,
                )
            except Exception:
                continue
            for trade in trades:
                if str(trade.market_id).strip() != market_id:
                    continue
                side = str(trade.side).upper().strip()
                if side not in {"YES", "NO"}:
                    continue
                sides[side].add(profile.address)

        total_count = len(sides["YES"]) + len(sides["NO"])
        if total_count <= 0:
            return None

        raw_market = await self._fetch_market_cached(market_id)
        if raw_market is None:
            return None

        dominant_side, dominant_wallets = _dominant_side(sides)
        dominant_count = len(dominant_wallets)
        score = self._normalized_score(dominant_count, total_count)
        return {
            "market_id": market_id,
            "question": raw_market.question,
            "yes_price": raw_market.yes_price,
            "whale_count": dominant_count,
            "dominant_whale_count": dominant_count,
            "total_whale_count": total_count,
            "dominant_side": dominant_side,
            "direction": dominant_side,
            "confidence": score,
            "size": 0.0,
        }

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

    def _evict_signal_cache(self, now: datetime, *, cache_window_seconds: int) -> None:
        ttl = max(int(cache_window_seconds), 1)
        stale_keys = [
            key
            for key, entry in self._signal_cache.items()
            if (now - entry.seen_at).total_seconds() >= ttl
        ]
        for key in stale_keys:
            del self._signal_cache[key]

    @staticmethod
    def _extract_tags(market: RawMarket) -> frozenset[str]:
        words = {
            part.strip().lower()
            for part in market.question.replace("?", " ").replace(",", " ").split()
            if part.strip()
        }
        return frozenset(set(market.tags).union(words))

    @staticmethod
    def _normalized_score(dominant_count: int, total_count: int) -> float:
        dominant_component = min(max(float(dominant_count) / 5.0, 0.0), 1.0)
        ratio_component = min(max(float(dominant_count) / max(float(total_count), 1.0), 0.0), 1.0)
        return min(max((0.7 * dominant_component) + (0.3 * ratio_component), 0.0), 1.0)
