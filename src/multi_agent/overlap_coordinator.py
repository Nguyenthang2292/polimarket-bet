from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable

from .focus_aware_provider import FocusAwareProvider
from .models import DomainPoolConfig
from .overlap_models import FocusMarket, MarketCandidate


@dataclass(slots=True)
class _MergedCandidate:
    market_id: str
    aggregate_score: float = 0.0
    sources: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)


class OverlapCoordinator:
    def __init__(
        self,
        providers: Iterable[FocusAwareProvider],
        *,
        focus_size: int = 0,
        provider_timeout_seconds: float = 15.0,
        min_candidate_sources: int = 1,
        source_weights: dict[str, float] | None = None,
        domain_pools: dict[str, DomainPoolConfig] | None = None,
    ) -> None:
        self._providers = list(providers)
        self._focus_size = max(int(focus_size), 0)
        self._provider_timeout_seconds = max(float(provider_timeout_seconds), 1.0)
        self._min_candidate_sources = max(int(min_candidate_sources), 1)
        self._source_weights = {
            str(name).strip(): max(float(weight), 0.0)
            for name, weight in (source_weights or {}).items()
            if str(name).strip()
        }
        self._domain_pools = dict(domain_pools or {})
        self._focus_markets: tuple[FocusMarket, ...] = ()
        self._focus_set: frozenset[str] = frozenset()
        self._lock = asyncio.Lock()
        self._logger = logging.getLogger("multi_agent.overlap_coordinator")

    @property
    def focus_set(self) -> frozenset[str]:
        return self._focus_set

    @property
    def focus_markets(self) -> tuple[FocusMarket, ...]:
        return self._focus_markets

    async def refresh(self) -> None:
        try:
            all_candidates, had_failures = await self._collect_candidates()
            selected = self._select_focus_markets(all_candidates)
            focus_set = frozenset(item.market_id for item in selected)
        except Exception:
            self._logger.exception("overlap_refresh_failed_keep_last_snapshot")
            return
        if had_failures and not selected:
            self._logger.warning("overlap_refresh_partial_failure_keep_last_snapshot")
            return

        async with self._lock:
            self._focus_markets = tuple(selected)
            self._focus_set = focus_set

    async def _collect_candidates(self) -> tuple[list[MarketCandidate], bool]:
        if not self._providers:
            return [], False
        tasks = [
            asyncio.wait_for(
                provider.get_candidates(),
                timeout=self._provider_timeout_seconds,
            )
            for provider in self._providers
        ]
        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        out: list[MarketCandidate] = []
        had_failures = False
        for provider, result in zip(self._providers, raw_results):
            provider_name = type(provider).__name__
            if isinstance(result, Exception):
                had_failures = True
                if isinstance(result, asyncio.TimeoutError):
                    self._logger.warning(
                        "overlap_provider_candidate_fetch_timeout provider=%s timeout=%.1fs",
                        provider_name,
                        self._provider_timeout_seconds,
                    )
                else:
                    self._logger.warning(
                        "overlap_provider_candidate_fetch_failed provider=%s error=%s",
                        provider_name,
                        result,
                    )
                continue
            for item in result:
                market_id = str(item.market_id).strip()
                source_agent = str(item.source_agent).strip()
                if not market_id or not source_agent:
                    continue
                out.append(item)
        return out, had_failures

    def _select_focus_markets(self, candidates: list[MarketCandidate]) -> list[FocusMarket]:
        merged: dict[str, _MergedCandidate] = {}
        now = datetime.now(timezone.utc)

        for candidate in candidates:
            market_id = str(candidate.market_id).strip()
            if not market_id:
                continue

            source_agent = str(candidate.source_agent).strip()
            source_weight = self._source_weights.get(source_agent, 1.0)
            freshness = self._freshness_bonus(candidate.discovered_at, now=now)
            increment = max(float(candidate.base_score), 0.0) * source_weight + freshness

            bucket = merged.setdefault(market_id, _MergedCandidate(market_id=market_id))
            bucket.aggregate_score += increment
            bucket.sources.add(source_agent)
            bucket.tags.update({tag.strip().lower() for tag in candidate.tags if tag.strip()})

        selected_raw: list[tuple[str, _MergedCandidate]] = []
        for market_id, merged_item in merged.items():
            if len(merged_item.sources) < self._min_candidate_sources:
                continue
            diversity_bonus = 0.15 * max(len(merged_item.sources) - 1, 0)
            merged_item.aggregate_score += diversity_bonus
            selected_raw.append((market_id, merged_item))

        selected_raw.sort(key=lambda item: item[1].aggregate_score, reverse=True)
        if not self._domain_pools:
            if self._focus_size == 0:
                return [
                    self._to_focus_market(item[0], item[1], now=now)
                    for item in selected_raw
                ]
            return [
                self._to_focus_market(item[0], item[1], now=now)
                for item in selected_raw[: self._focus_size]
            ]

        by_pool: dict[str, list[tuple[str, _MergedCandidate]]] = defaultdict(list)
        for market_id, merged_item in selected_raw:
            pool_name = self._resolve_domain_pool(merged_item.tags)
            by_pool[pool_name].append((market_id, merged_item))

        selected: list[FocusMarket] = []
        pool_names = sorted(by_pool)
        if not pool_names:
            return selected

        index = 0
        limit = self._focus_size or len(selected_raw)
        while len(selected) < limit:
            progressed = False
            for pool_name in pool_names:
                pool_items = by_pool[pool_name]
                if index >= len(pool_items):
                    continue
                market_id, merged_item = pool_items[index]
                selected.append(self._to_focus_market(market_id, merged_item, now=now, domain_pool=pool_name))
                progressed = True
                if len(selected) >= limit:
                    break
            if not progressed:
                break
            index += 1

        return selected

    @staticmethod
    def _freshness_bonus(discovered_at: datetime, *, now: datetime) -> float:
        target = discovered_at
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        age_seconds = max((now - target).total_seconds(), 0.0)
        # Keep freshness contribution minor: max 0.05 down to 0 over 10 minutes.
        return max(0.0, 0.05 * (1.0 - min(age_seconds / 600.0, 1.0)))

    def _resolve_domain_pool(self, tags: set[str]) -> str:
        normalized = {tag.strip().lower() for tag in tags if tag.strip()}
        for name, pool_cfg in self._domain_pools.items():
            keywords = {item.strip().lower() for item in pool_cfg.keywords if item.strip()}
            if keywords.intersection(normalized):
                return name
        return "default"

    def _to_focus_market(
        self,
        market_id: str,
        merged: _MergedCandidate,
        *,
        now: datetime,
        domain_pool: str | None = None,
    ) -> FocusMarket:
        return FocusMarket(
            market_id=market_id,
            aggregate_score=merged.aggregate_score,
            contributing_agents=frozenset(merged.sources),
            domain_pool=domain_pool or self._resolve_domain_pool(merged.tags),
            selected_at=now,
        )
