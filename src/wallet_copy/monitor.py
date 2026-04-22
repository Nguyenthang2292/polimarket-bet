from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, cast

import httpx

from .models import NewPositionEvent, WalletCopyMonitorConfig, WalletTrade, utc_now
from .repository import WalletCopyRepository

LOGGER = logging.getLogger(__name__)
_DATA_API_HOST = "https://data-api.polymarket.com"


class _EventBusLike(Protocol):
    async def publish(self, event: Any) -> None:
        ...


class WalletActivityMonitor:
    def __init__(
        self,
        *,
        repo: WalletCopyRepository,
        signal_queue: asyncio.Queue[NewPositionEvent],
        monitor_config: WalletCopyMonitorConfig,
        event_bus: _EventBusLike | None = None,
        data_api_host: str = _DATA_API_HOST,
    ) -> None:
        self._repo = repo
        self._signal_queue = signal_queue
        self._event_bus = event_bus
        self._poll_interval_sec = max(int(monitor_config.poll_interval_sec), 1)
        self._min_position_size_usdc = max(float(monitor_config.min_source_position_usdc), 0.0)
        self._data_api_host = str(data_api_host or _DATA_API_HOST).rstrip("/")

        self._last_known: dict[str, dict[str, dict[str, Any]]] = {}
        self._initialized_wallets: set[str] = set()
        self._stopped = False

    async def run(self) -> None:
        self._stopped = False
        while not self._stopped:
            await self.run_once()
            await asyncio.sleep(self._poll_interval_sec)

    async def run_once(self) -> None:
        tracked_wallets = self._repo.get_tracked_wallets(limit=100)
        if not tracked_wallets:
            return

        tasks = [self._check_wallet(address) for address in tracked_wallets]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                LOGGER.warning("wallet_copy_monitor_wallet_failed", extra={"error": str(result)})
                continue
            events = cast(list[NewPositionEvent], result)
            for event in events:
                await self._signal_queue.put(event)
                if self._event_bus is not None:
                    await self._event_bus.publish(event)

    def stop(self) -> None:
        self._stopped = True

    async def _check_wallet(self, address: str) -> list[NewPositionEvent]:
        current = await self._fetch_open_positions(address)
        previous = self._last_known.get(address, {})

        if address not in self._initialized_wallets:
            self._last_known[address] = current
            self._initialized_wallets.add(address)
            return []

        now = utc_now()
        events: list[NewPositionEvent] = []

        for market_id, snap in current.items():
            if market_id in previous:
                continue

            size_usdc = float(snap.get("size", 0.0)) * float(snap.get("price", 0.0))
            if size_usdc < self._min_position_size_usdc:
                LOGGER.info(
                    "wallet_copy_position_skipped_too_small",
                    extra={
                        "wallet": address,
                        "market_id": market_id,
                        "size_usdc": round(size_usdc, 2),
                        "min_usdc": self._min_position_size_usdc,
                    },
                )
                continue

            profile = self._repo.get_wallet_profile(address)
            side = cast(Literal["YES", "NO"], str(snap.get("side") or "YES"))
            wallet_score = float(profile.score) if profile is not None else 70.0
            LOGGER.info(
                "wallet_copy_position_detected",
                extra={
                    "wallet": address,
                    "market_id": market_id,
                    "side": side,
                    "size_usdc": round(size_usdc, 2),
                    "entry_price": round(float(snap.get("price") or 0.0), 4),
                    "wallet_score": round(wallet_score, 1),
                },
            )
            event = NewPositionEvent(
                wallet_address=address,
                market_id=market_id,
                token_id=str(snap.get("token_id") or ""),
                side=side,
                size_usdc=size_usdc,
                entry_price=float(snap.get("price") or 0.0),
                detected_at=now,
                wallet_score=wallet_score,
            )
            events.append(event)

            trade = WalletTrade(
                id=f"{address}#{market_id}#{int(now.timestamp())}",
                wallet_address=address,
                market_id=market_id,
                side=side,
                entry_price=event.entry_price,
                exit_price=None,
                size=float(snap.get("size") or 0.0),
                stake_usdc=size_usdc,
                outcome="OPEN",
                pnl_usdc=None,
                opened_at=now,
                closed_at=None,
                data_source="clob_api",
            )
            self._repo.upsert_wallet_trade(trade)

        for market_id in previous:
            if market_id in current:
                continue
            self._repo.close_wallet_trade(
                wallet_address=address,
                market_id=market_id,
                closed_at=now,
            )

        self._last_known[address] = current
        return events

    async def _fetch_open_positions(self, address: str) -> dict[str, dict[str, Any]]:
        params = {"user": address, "sizeThreshold": "0.01"}
        async with httpx.AsyncClient(timeout=8.0) as client:
            response = await client.get(f"{self._data_api_host}/positions", params=params)
        if response.status_code != 200:
            raise RuntimeError(f"positions api failed status={response.status_code}")
        payload = response.json()
        if not isinstance(payload, list):
            return {}

        snapshots: dict[str, dict[str, Any]] = {}
        for item in payload:
            if not isinstance(item, dict):
                continue
            market_id = str(item.get("conditionId") or item.get("market_id") or item.get("marketId") or "").strip()
            token_id = str(item.get("asset") or item.get("token_id") or "").strip()
            if not market_id or not token_id:
                continue

            size = _safe_float(item.get("size"), 0.0)
            price = _safe_float(item.get("curPrice"), _safe_float(item.get("avgPrice"), 0.0))
            side = _normalize_side(item.get("outcome"))
            if size <= 0.0 or price <= 0.0:
                continue
            snapshots[market_id] = {
                "token_id": token_id,
                "side": side,
                "size": size,
                "price": price,
            }
        return snapshots


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _normalize_side(value: Any) -> Literal["YES", "NO"]:
    text = str(value or "").strip().upper()
    if text in {"NO", "DOWN"}:
        return "NO"
    return "YES"
