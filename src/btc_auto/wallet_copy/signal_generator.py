from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

import httpx

from .models import NewPositionEvent, WalletCopySignalConfig
from .repository import WalletCopyRepository

LOGGER = logging.getLogger(__name__)
_GAMMA_BASE = "https://gamma-api.polymarket.com"


@dataclass(slots=True)
class MarketSnapshot:
    market_id: str
    resolve_time: datetime
    liquidity: float
    implied_prob_yes: float
    is_active: bool


class MarketSnapshotProvider(Protocol):
    async def get_market_snapshot(self, market_id: str) -> MarketSnapshot | None: ...


class PolymarketMarketSnapshotProvider:
    def __init__(self, *, gamma_base_url: str = _GAMMA_BASE, timeout: float = 8.0) -> None:
        self._base_url = str(gamma_base_url or _GAMMA_BASE).rstrip("/")
        self._timeout = max(float(timeout), 0.5)

    async def get_market_snapshot(self, market_id: str) -> MarketSnapshot | None:
        params = {"id": market_id, "limit": "1"}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{self._base_url}/markets", params=params)
        if response.status_code != 200:
            return None
        payload = response.json()
        row = _extract_first_row(payload)
        if row is None:
            return None

        resolve_time = _parse_datetime(
            row.get("endDate")
            or row.get("resolve_time")
            or row.get("end_date")
        )
        if resolve_time is None:
            return None

        implied_prob_yes = _compute_implied_yes(row)
        return MarketSnapshot(
            market_id=str(row.get("id") or market_id),
            resolve_time=resolve_time,
            liquidity=_safe_float(row.get("liquidity"), 0.0),
            implied_prob_yes=implied_prob_yes,
            is_active=not bool(row.get("closed") or row.get("resolved") or row.get("archived")),
        )


class CopySignalGenerator:
    def __init__(
        self,
        *,
        repo: WalletCopyRepository,
        market_client: MarketSnapshotProvider,
        signal_queue: asyncio.Queue[NewPositionEvent],
        config: WalletCopySignalConfig,
    ) -> None:
        self._repo = repo
        self._market = market_client
        self._queue = signal_queue
        self._config = config
        self._last_reject_reason: str | None = None
        self._pipeline: list[Callable[..., bool]] = [
            self._check_market_still_active,
            self._check_time_to_resolution,
            self._check_liquidity_sufficient,
            self._check_not_already_in_position,
            self._check_no_recent_duplicate,
            self._check_current_price_acceptable,
        ]

    async def next_signal(self) -> NewPositionEvent | None:
        self._last_reject_reason = None
        try:
            event = self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None

        market = await self._market.get_market_snapshot(event.market_id)
        if market is None:
            self._last_reject_reason = "market_not_found"
            return None

        for check in self._pipeline:
            if not check(event=event, market=market):
                self._last_reject_reason = check.__name__
                LOGGER.info(
                    "wallet_copy_signal_rejected",
                    extra={
                        "reason": check.__name__,
                        "wallet": event.wallet_address,
                        "market_id": event.market_id,
                    },
                )
                return None

        event.resolve_time = market.resolve_time
        LOGGER.info(
            "wallet_copy_signal_accepted",
            extra={
                "wallet": event.wallet_address,
                "market_id": event.market_id,
                "side": event.side,
                "entry_price": round(float(event.entry_price), 4),
                "size_usdc": round(float(event.size_usdc), 2),
                "wallet_score": round(float(event.wallet_score), 1),
            },
        )
        return event

    def consume_last_reject_reason(self) -> str | None:
        reason = self._last_reject_reason
        self._last_reject_reason = None
        return reason

    def _check_market_still_active(self, *, event: NewPositionEvent, market: MarketSnapshot) -> bool:
        _ = event
        return bool(market.is_active)

    def _check_time_to_resolution(self, *, event: NewPositionEvent, market: MarketSnapshot) -> bool:
        _ = event
        now = datetime.now(timezone.utc)
        remaining_hours = (market.resolve_time - now).total_seconds() / 3600.0
        return remaining_hours >= float(self._config.min_hours_to_resolution)

    def _check_liquidity_sufficient(self, *, event: NewPositionEvent, market: MarketSnapshot) -> bool:
        _ = event
        return float(market.liquidity) >= float(self._config.min_liquidity_usdc)

    def _check_not_already_in_position(self, *, event: NewPositionEvent, market: MarketSnapshot) -> bool:
        _ = market
        return not self._repo.has_open_copy_position(market_id=event.market_id, side=event.side)

    def _check_no_recent_duplicate(self, *, event: NewPositionEvent, market: MarketSnapshot) -> bool:
        _ = market
        return not self._repo.has_recent_wallet_trade(
            wallet_address=event.wallet_address,
            market_id=event.market_id,
            within_minutes=int(self._config.dedup_window_minutes),
        )

    def _check_current_price_acceptable(self, *, event: NewPositionEvent, market: MarketSnapshot) -> bool:
        drift = abs(float(market.implied_prob_yes) - float(event.entry_price))
        max_drift = float(self._config.max_price_drift_pct) / 100.0
        return drift <= max_drift


def _extract_first_row(payload: Any) -> dict[str, Any] | None:
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict):
                return cast_dict(item)
        return None
    if isinstance(payload, dict):
        return cast_dict(payload)
    return None


def cast_dict(value: dict[Any, Any]) -> dict[str, Any]:
    return {str(key): inner for key, inner in value.items()}


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _compute_implied_yes(row: dict[str, Any]) -> float:
    yes = _safe_float(row.get("bestBid"), float("nan"))
    ask = _safe_float(row.get("bestAsk"), float("nan"))
    if yes == yes and ask == ask:
        return max(0.0, min((yes + ask) / 2.0, 1.0))
    direct = _safe_float(
        row.get("price")
        or row.get("yesPrice")
        or row.get("implied_prob_yes"),
        0.0,
    )
    if direct > 1.0:
        direct = direct / 100.0
    return max(0.0, min(direct, 1.0))
