from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Protocol

import httpx
import structlog

from src.live_trading.information_ledger import InformationTradeLedger

logger = structlog.get_logger()


class InformationSettlementProvider(Protocol):
    async def resolve_market_outcome(self, market_id: str) -> int | None:
        """Returns realized YES outcome: 1 for YES, 0 for NO, None when unknown."""
        ...


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_outcomes(raw_outcomes: Any) -> list[str] | None:
    if isinstance(raw_outcomes, list):
        return [str(item) for item in raw_outcomes]
    if isinstance(raw_outcomes, str):
        try:
            parsed = json.loads(raw_outcomes)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    return None


def _label_to_yes_outcome(label: str) -> int | None:
    normalized = str(label).strip().lower()
    if normalized in {"yes", "true", "1"}:
        return 1
    if normalized in {"no", "false", "0"}:
        return 0
    return None


def _resolve_yes_outcome_from_market_payload(market: dict[str, Any]) -> int | None:
    outcome_index = _as_int(market.get("outcome"))
    outcomes = _parse_outcomes(market.get("outcomes"))
    if outcome_index is None or not outcomes:
        return None
    if outcome_index < 0 or outcome_index >= len(outcomes):
        return None
    return _label_to_yes_outcome(outcomes[outcome_index])


class GammaSettlementProvider:
    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout

    async def resolve_market_outcome(self, market_id: str) -> int | None:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(
                    "https://gamma-api.polymarket.com/markets",
                    params={"id": market_id, "limit": "1"},
                )
            if response.status_code != 200:
                return None
            data = response.json()
            if not data or not isinstance(data, list):
                return None
            market = data[0]
            if not isinstance(market, dict):
                return None
            if not (market.get("resolved") is True or market.get("closed") is True):
                return None
            return _resolve_yes_outcome_from_market_payload(market)
        except Exception as exc:
            logger.warning("reconciler.gamma_resolve_failed", market_id=market_id, error=str(exc))
            return None


class InformationSettlementReconciler:
    def __init__(
        self,
        ledger: InformationTradeLedger,
        provider: InformationSettlementProvider | None = None,
        interval_sec: int = 300,
        max_records_per_cycle: int = 100,
    ) -> None:
        self.ledger = ledger
        self.provider = provider or GammaSettlementProvider()
        self.interval_sec = max(int(interval_sec), 1)
        self.max_records_per_cycle = max(int(max_records_per_cycle), 1)
        self._stop_event = threading.Event()

    def request_stop(self) -> None:
        self._stop_event.set()

    async def run(self) -> None:
        self._stop_event.clear()
        logger.info("reconciler.started", interval_sec=self.interval_sec)
        try:
            while not self._stop_event.is_set():
                try:
                    await self.reconcile_once()
                except Exception as exc:
                    logger.error("reconciler.cycle_failed", error=str(exc))
                await self._sleep_with_stop(self.interval_sec)
        finally:
            logger.info("reconciler.stopped")

    async def _sleep_with_stop(self, timeout_sec: float) -> None:
        remaining = max(float(timeout_sec), 0.0)
        while remaining > 0 and not self._stop_event.is_set():
            step = min(0.5, remaining)
            await asyncio.sleep(step)
            remaining -= step

    async def reconcile_once(self) -> None:
        open_records = self.ledger.list_open_records(limit=self.max_records_per_cycle)
        if not open_records:
            return

        logger.info("reconciler.reconcile_start", count=len(open_records))
        for record in open_records:
            if self._stop_event.is_set():
                break

            market_id = record["market_id"]
            record_id = record["id"]
            outcome = await self.provider.resolve_market_outcome(market_id)
            if outcome is None:
                continue

            self.ledger.record_settlement(
                record_id=record_id,
                realized_yes_outcome=outcome,
                settlement_source="gamma_api",
            )
            logger.info(
                "reconciler.record_settled",
                record_id=record_id,
                market_id=market_id,
                outcome=outcome,
            )
