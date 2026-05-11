from __future__ import annotations

import asyncio
import sqlite3
import time
import uuid
from datetime import datetime
from typing import Any, Literal, Protocol, cast

import structlog

from src.config import settings
from src.events.schemas import MarketCandidateEvent, utc_now
from src.execution.close_coordinator import PositionCloseCoordinator
from src.execution.market_close_executor import MarketCloseExecutor
from src.execution.positions_api_provider import PositionsApiProvider
from src.ingestion.polymarket_client import PolymarketClient
from src.live_trading.information_ledger import InformationTradeLedger
from src.pipeline.thesis_evaluator import (
    CachedThesisRevalidationResult,
    CurrentMarketSnapshot,
    CurrentPositionSnapshot,
    EntrySignalSnapshot,
)


logger = structlog.get_logger()


class RevalidationEvaluatorLike(Protocol):
    def evaluate(
        self,
        *,
        entry: EntrySignalSnapshot,
        market: CurrentMarketSnapshot,
        position: CurrentPositionSnapshot,
    ) -> CachedThesisRevalidationResult: ...


class PositionThesisRevalidationService:
    def __init__(
        self,
        ledger: InformationTradeLedger,
        evaluator: RevalidationEvaluatorLike,
        position_provider: PositionsApiProvider,
        close_executor: MarketCloseExecutor,
        close_coordinator: PositionCloseCoordinator,
        market_client: PolymarketClient | None = None,
        poll_interval_sec: int = 60,
        min_age_sec: int = 1800,
        max_per_cycle: int = 5,
        min_recheck_sec: int = 900,
        require_complete_entry_snapshot: bool = True,
    ) -> None:
        self._ledger = ledger
        self._evaluator = evaluator
        self._position_provider = position_provider
        self._close_executor = close_executor
        self._close_coordinator = close_coordinator
        self._market_client = market_client or PolymarketClient()
        self._poll_interval = poll_interval_sec
        self._min_age_sec = min_age_sec
        self._max_per_cycle = max_per_cycle
        self._min_recheck_sec = min_recheck_sec
        self._require_complete_entry_snapshot = require_complete_entry_snapshot
        self._stop_event = asyncio.locks.Event()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._task is not None:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop())
        logger.info(
            "position_revalidation.started",
            poll_interval=self._poll_interval,
            min_age_sec=self._min_age_sec,
            min_recheck_sec=self._min_recheck_sec,
        )

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            await self._task
            self._task = None
        logger.info("position_revalidation.stopped")

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.revalidate_once()
            except Exception as exc:
                logger.error("position_revalidation.cycle_failed", error=str(exc))

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._poll_interval)
            except asyncio.TimeoutError:
                pass

    async def revalidate_once(self) -> None:
        if not settings.position_revalidation_enabled:
            return

        shadow_only_mode = bool(getattr(settings, "position_revalidation_shadow_only", False))
        logger.info(
            "position_revalidation.scan_started",
            shadow_only=shadow_only_mode,
            max_per_cycle=self._max_per_cycle,
            min_age_sec=self._min_age_sec,
            min_recheck_sec=self._min_recheck_sec,
        )

        tracked_positions = self._ledger.list_tracked_open_positions()
        if not tracked_positions:
            logger.info("position_revalidation.llm_calls_total", total=0, processed=0)
            return

        current_wallet_positions = {p.token_id: p for p in self._position_provider.sync_positions()}
        now_ts = time.time()
        due_records: list[tuple[sqlite3.Row, Any, float, float, float, float, float]] = []

        for row in tracked_positions:
            token_id = str(row["token_id"])
            market_id = str(row["market_id"])
            if self._close_coordinator.is_token_closing(token_id) or self._close_coordinator.is_market_closing(market_id):
                self._log_skip(market_id=market_id, token_id=token_id, reason="already_closing")
                continue

            if token_id not in current_wallet_positions:
                self._log_skip(market_id=market_id, token_id=token_id, reason="token_not_in_wallet")
                continue

            pos = current_wallet_positions[token_id]
            if getattr(pos, "net_qty", 0.0) <= 0.0:
                self._log_skip(market_id=market_id, token_id=token_id, reason="non_positive_position_qty")
                continue

            opened_at = _parse_iso_dt(_row_value(row, "created_at"))
            if opened_at is None:
                self._log_skip(market_id=market_id, token_id=token_id, reason="missing_created_at")
                continue

            age_sec = (utc_now() - opened_at).total_seconds()
            if age_sec < self._min_age_sec:
                self._log_skip(market_id=market_id, token_id=token_id, reason="min_age_not_met")
                continue

            if self._recently_revalidated(row=row, now_ts=now_ts):
                self._log_skip(market_id=market_id, token_id=token_id, reason="min_recheck_not_met")
                continue

            best_bid = pos.best_bid
            if best_bid is None:
                if not settings.position_revalidation_allow_stale_quote_close:
                    self._log_skip(market_id=market_id, token_id=token_id, reason="missing_best_bid")
                    continue
                best_bid = pos.mark_price or 0.0

            slippage_reserve = float(settings.position_revalidation_slippage_reserve_pct) / 100.0
            exit_price = float(best_bid) * (1.0 - slippage_reserve)
            entry_cost_usdc = _entry_cost_usdc(row)
            if entry_cost_usdc <= 0:
                self._log_skip(market_id=market_id, token_id=token_id, reason="missing_entry_cost")
                continue

            est_value = float(exit_price) * float(pos.net_qty)
            est_pnl = est_value - entry_cost_usdc
            est_pnl_pct = (est_pnl / entry_cost_usdc) * 100.0
            if (
                est_pnl < float(settings.position_revalidation_min_pnl_usdc)
                or est_pnl_pct < float(settings.position_revalidation_min_pnl_pct)
            ):
                self._log_skip(market_id=market_id, token_id=token_id, reason="not_profitably_closeable")
                continue

            due_records.append((row, pos, age_sec, est_pnl, est_pnl_pct, exit_price, entry_cost_usdc))

        if not due_records:
            logger.info("position_revalidation.llm_calls_total", total=0, processed=0)
            return

        due_records = due_records[: self._max_per_cycle]
        logger.info("position_revalidation.processing_batch", count=len(due_records))

        try:
            markets = await self._market_client.fetch_sports_markets()
            market_map = {m.market_id: m for m in markets}
            token_map: dict[str, MarketCandidateEvent] = {}
            for market in markets:
                token_map[market.token_yes] = market
                token_map[market.token_no] = market
        except Exception as exc:
            logger.error("position_revalidation.fetch_markets_failed", error=str(exc))
            logger.info("position_revalidation.llm_calls_total", total=0, processed=0)
            return

        processed = 0
        for row, pos, _, est_pnl, est_pnl_pct, exit_price, entry_cost_usdc in due_records:
            if self._stop_event.is_set():
                break

            token_id = str(row["token_id"])
            market_id = str(row["market_id"])
            candidate = token_map.get(token_id) or market_map.get(market_id)
            if candidate is None:
                self._log_skip(market_id=market_id, token_id=token_id, reason="candidate_not_found")
                continue

            entry_snapshot = self._build_entry_snapshot(row)
            if entry_snapshot is None:
                self._ledger.record_revalidation(str(row["id"]), "SKIPPED", "missing_entry_snapshot")
                self._log_skip(market_id=market_id, token_id=token_id, reason="missing_entry_snapshot")
                continue

            logger.info(
                "position_revalidation.snapshot_loaded",
                market_id=market_id,
                token_id=token_id,
                side=entry_snapshot.side,
                probability_source=entry_snapshot.entry_probability_source,
            )

            market_snapshot = CurrentMarketSnapshot(
                market_id=candidate.market_id,
                current_market_yes_probability=float(candidate.implied_prob_yes),
                current_exit_bid=float(exit_price),
            )
            position_snapshot = CurrentPositionSnapshot(
                token_id=token_id,
                market_id=market_id,
                net_qty=float(pos.net_qty),
                estimated_close_pnl=float(est_pnl),
                estimated_close_pnl_pct=float(est_pnl_pct),
                entry_cost_usdc=float(entry_cost_usdc),
            )

            try:
                result = self._evaluator.evaluate(
                    entry=entry_snapshot,
                    market=market_snapshot,
                    position=position_snapshot,
                )
                processed += 1

                if result.approved:
                    status = "WOULD_PASS" if shadow_only_mode else "PASSED"
                    self._ledger.record_revalidation(str(row["id"]), status, result.reason)
                    logger.info(
                        "position_revalidation.thesis_passed",
                        market_id=market_id,
                        token_id=token_id,
                        status=status,
                        reason=result.reason,
                        failed_gate=result.failed_gate,
                    )
                    continue

                logger.info(
                    "position_revalidation.thesis_failed",
                    market_id=market_id,
                    token_id=token_id,
                    reason=result.reason,
                    failed_gate=result.failed_gate,
                )
                if shadow_only_mode:
                    self._ledger.record_revalidation(str(row["id"]), "WOULD_CLOSE", result.reason)
                    logger.info(
                        "position_revalidation.shadow_would_close",
                        market_id=market_id,
                        token_id=token_id,
                        reason=result.reason,
                    )
                    continue

                if not self._close_coordinator.try_acquire(token_id, market_id, "thesis_revalidation"):
                    self._ledger.record_revalidation(str(row["id"]), "SKIPPED", "close_busy")
                    self._log_skip(market_id=market_id, token_id=token_id, reason="close_busy")
                    continue

                try:
                    logger.info("position_revalidation.close_requested", market_id=market_id, token_id=token_id)
                    close_result = await self._close_executor.close_position(
                        pos,
                        idempotency_key=f"reval-{token_id}-{uuid.uuid4().hex[:12]}",
                        override_qty=pos.net_qty,
                    )
                    if close_result.success:
                        self._ledger.record_early_close(
                            str(row["id"]),
                            close_order_id=close_result.order_id,
                            close_reason=settings.position_revalidation_close_reason,
                        )
                        logger.info(
                            "position_revalidation.close_result",
                            market_id=market_id,
                            token_id=token_id,
                            success=True,
                            order_id=close_result.order_id,
                        )
                    else:
                        self._ledger.record_revalidation(str(row["id"]), "CLOSE_FAILED", close_result.error)
                        logger.error(
                            "position_revalidation.close_result",
                            market_id=market_id,
                            token_id=token_id,
                            success=False,
                            error=close_result.error,
                        )
                finally:
                    self._close_coordinator.release(token_id, market_id)

            except Exception as exc:
                self._ledger.record_revalidation(str(row["id"]), "ERROR", str(exc))
                logger.error("position_revalidation.eval_failed", market_id=market_id, error=str(exc))

        logger.info("position_revalidation.llm_calls_total", total=0, processed=processed)

    def _build_entry_snapshot(self, row: sqlite3.Row) -> EntrySignalSnapshot | None:
        side_raw = str(_row_value(row, "side") or "").upper().strip()
        if side_raw not in {"YES", "NO"}:
            return None

        entry_market = _to_float(_row_value(row, "p_market"))
        entry_model = _to_float(_row_value(row, "p_model"))
        if entry_market is None or entry_model is None:
            return None

        if self._require_complete_entry_snapshot:
            required_keys = (
                "entry_confidence_score",
                "entry_agreement_ratio",
                "entry_source_quality",
                "entry_edge_score",
                "entry_final_confidence",
                "entry_probability_source",
                "ev_per_share",
            )
            if any(_row_value(row, key) is None for key in required_keys):
                return None

        return EntrySignalSnapshot(
            market_id=str(_row_value(row, "market_id") or ""),
            side=cast(Literal["YES", "NO"], side_raw),
            entry_market_yes_probability=entry_market,
            entry_model_yes_probability=entry_model,
            entry_probability_source=str(_row_value(row, "entry_probability_source") or "").strip() or None,
            entry_information_ev_per_share=_to_float(_row_value(row, "ev_per_share")),
            entry_confidence_score=_to_float(_row_value(row, "entry_confidence_score")),
            entry_agreement_ratio=_to_float(_row_value(row, "entry_agreement_ratio")),
            entry_source_quality=_to_float(_row_value(row, "entry_source_quality")),
            entry_edge_score=_to_float(_row_value(row, "entry_edge_score")),
            entry_final_confidence=_to_float(_row_value(row, "entry_final_confidence")),
        )

    def _recently_revalidated(self, *, row: sqlite3.Row, now_ts: float) -> bool:
        last_revalidated_at = _parse_iso_dt(_row_value(row, "last_revalidated_at"))
        if last_revalidated_at is None:
            return False
        elapsed = now_ts - last_revalidated_at.timestamp()
        return elapsed < self._min_recheck_sec

    @staticmethod
    def _log_skip(*, market_id: str, token_id: str, reason: str) -> None:
        logger.info(
            "position_revalidation.position_skipped",
            market_id=market_id,
            token_id=token_id,
            reason=reason,
        )


def _parse_iso_dt(value: object) -> datetime | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _row_value(row: sqlite3.Row, key: str) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[key]
    except Exception:
        return None


def _entry_cost_usdc(row: sqlite3.Row) -> float:
    fill_price = _to_float(_row_value(row, "fill_price"))
    fill_size = _to_float(_row_value(row, "fill_size"))
    if fill_price is not None and fill_size is not None and fill_price > 0.0 and fill_size > 0.0:
        return fill_price * fill_size
    stake_usdc = _to_float(_row_value(row, "stake_usdc"))
    if stake_usdc is not None:
        return stake_usdc
    return 0.0
