from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any, Protocol

import structlog

from src.config import settings
from src.events.schemas import EnrichedSignalEvent, MarketCandidateEvent, TradeDecisionEvent, utc_now
from src.execution.close_coordinator import PositionCloseCoordinator
from src.execution.market_close_executor import MarketCloseExecutor
from src.execution.positions_api_provider import PositionsApiProvider
from src.ingestion.polymarket_client import PolymarketClient
from src.live_trading.information_ledger import InformationTradeLedger
from src.pipeline.bayesian_updater import BayesianUpdater
from src.pipeline.thesis_evaluator import EntryThesisEvaluator


logger = structlog.get_logger()


class EnrichmentServiceLike(Protocol):
    async def enrich_only(self, event: MarketCandidateEvent) -> Any: ...


class PositionThesisRevalidationService:
    def __init__(
        self,
        ledger: InformationTradeLedger,
        evaluator: EntryThesisEvaluator,
        position_provider: PositionsApiProvider,
        close_executor: MarketCloseExecutor,
        close_coordinator: PositionCloseCoordinator,
        enrichment_service: EnrichmentServiceLike,
        bayesian_updater: BayesianUpdater,
        market_client: PolymarketClient | None = None,
        poll_interval_sec: int = 60,
        min_age_sec: int = 1800,
        max_per_cycle: int = 5,
        enrichment_cooldown_sec: int = 900,
    ) -> None:
        self._ledger = ledger
        self._evaluator = evaluator
        self._position_provider = position_provider
        self._close_executor = close_executor
        self._close_coordinator = close_coordinator
        self._enrichment_service = enrichment_service
        self._bayesian_updater = bayesian_updater
        self._market_client = market_client or PolymarketClient()
        
        self._poll_interval = poll_interval_sec
        self._min_age_sec = min_age_sec
        self._max_per_cycle = max_per_cycle
        self._enrichment_cooldown_sec = enrichment_cooldown_sec
        
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._enrichment_cache: dict[str, float] = {}  # market_id -> last_enrich_time

    async def start(self) -> None:
        if self._task is not None:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop())
        logger.info("revalidation.started", poll_interval=self._poll_interval, min_age=self._min_age_sec)

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            await self._task
            self._task = None
        logger.info("revalidation.stopped")

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.revalidate_once()
            except Exception as exc:
                logger.error("revalidation.cycle_failed", error=str(exc))
            
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._poll_interval)
            except asyncio.TimeoutError:
                pass

    async def revalidate_once(self) -> None:
        if not settings.position_revalidation_enabled:
            return

        # 1. Sync positions and tracked entries
        tracked_positions = self._ledger.list_tracked_open_positions()
        if not tracked_positions:
            return

        # authoritative current positions from provider
        current_wallet_positions = {p.token_id: p for p in self._position_provider.sync_positions()}
        
        # 2. Filter due positions
        now_ts = time.time()
        due_records = []
        for row in tracked_positions:
            token_id = row["token_id"]
            if token_id not in current_wallet_positions:
                continue
            
            pos = current_wallet_positions[token_id]
            
            # Age check
            opened_at = datetime.fromisoformat(row["created_at"])
            age_sec = (utc_now() - opened_at).total_seconds()
            if age_sec < self._min_age_sec:
                continue
            
            # P&L check (Must be profitable based on executable bid)
            bid = pos.best_bid
            if bid is None:
                if not settings.position_revalidation_allow_stale_quote_close:
                    continue
                bid = pos.mark_price or 0.0

            slippage_reserve = float(settings.position_revalidation_slippage_reserve_pct) / 100.0
            exit_price = bid * (1.0 - slippage_reserve)
            
            cost_usdc = row["fill_price"] * row["fill_size"] if row["fill_price"] else (row["stake_usdc"] or 0.0)
            if not cost_usdc:
                continue
                
            est_value = exit_price * pos.net_qty
            est_pnl = est_value - cost_usdc
            est_pnl_pct = (est_pnl / cost_usdc * 100.0)
            
            if est_pnl < settings.position_revalidation_min_pnl_usdc or est_pnl_pct < settings.position_revalidation_min_pnl_pct:
                continue
            
            due_records.append((row, pos, age_sec, est_pnl, est_pnl_pct))

        if not due_records:
            return

        # Bounded batch
        due_records = due_records[:self._max_per_cycle]
        logger.info("revalidation.processing_batch", count=len(due_records))

        # 3. Resolve candidates and evaluate
        # Pre-fetch markets for matching
        try:
            markets = await self._market_client.fetch_sports_markets()
            market_map = {m.market_id: m for m in markets}
            # Also map by tokens for robust matching
            token_map = {}
            for m in markets:
                token_map[m.token_yes] = m
                token_map[m.token_no] = m
        except Exception as exc:
            logger.error("revalidation.fetch_markets_failed", error=str(exc))
            return

        for row, pos, age_sec, est_pnl, est_pnl_pct in due_records:
            if self._stop_event.is_set():
                break

            token_id = row["token_id"]
            market_id = row["market_id"]
            
            # Find current candidate
            candidate = token_map.get(token_id) or market_map.get(market_id)
            if not candidate:
                logger.warning("revalidation.candidate_not_found", market_id=market_id, token_id=token_id)
                continue

            # Enrichment cooldown
            last_enrich = self._enrichment_cache.get(candidate.market_id, 0.0)
            if (now_ts - last_enrich) < self._enrichment_cooldown_sec:
                # We can still revalidate with stale signal if needed, 
                # but usually we want a fresh one if we are going to close.
                # If we have NO cached signal, we MUST enrich.
                pass

            try:
                # Refresh enrichment
                signal = await self._enrichment_service.enrich_only(candidate)
                self._enrichment_cache[candidate.market_id] = now_ts
                
                # Bayesian Update
                signal = self._bayesian_updater.update_signal(candidate, signal)
                
                # Thesis Evaluation
                result = self._evaluator.evaluate(candidate, signal)
                
                if result.approved:
                    self._ledger.record_revalidation(row["id"], "PASSED", result.reason)
                    logger.info("revalidation.thesis_passed", market_id=market_id, token_id=token_id)
                    continue

                # Thesis FAILED + Profitable -> CLOSE
                logger.info(
                    "revalidation.thesis_failed_profit_exit", 
                    market_id=market_id, 
                    reason=result.reason,
                    pnl_usdc=round(est_pnl, 2),
                    pnl_pct=round(est_pnl_pct, 2)
                )
                
                # 4. Request Close
                if self._close_coordinator.try_acquire(token_id, market_id, "thesis_revalidation"):
                    try:
                        # Immediate close
                        close_result = await self._close_executor.close_position(
                            pos,
                            idempotency_key=f"reval-{token_id}-{int(now_ts)}",
                            override_qty=pos.net_qty
                        )
                        
                        if close_result.success:
                            self._ledger.record_early_close(
                                row["id"], 
                                close_order_id=close_result.order_id,
                                close_reason=settings.position_revalidation_close_reason
                            )
                            logger.info("revalidation.close_success", market_id=market_id, order_id=close_result.order_id)
                        else:
                            logger.error("revalidation.close_failed", market_id=market_id, error=close_result.error)
                            self._ledger.record_revalidation(row["id"], "CLOSE_FAILED", close_result.error)
                    finally:
                        self._close_coordinator.release(token_id, market_id)
                else:
                    logger.info("revalidation.close_busy", market_id=market_id, token_id=token_id)

            except Exception as exc:
                logger.error("revalidation.eval_failed", market_id=market_id, error=str(exc))
                self._ledger.record_revalidation(row["id"], "ERROR", str(exc))
