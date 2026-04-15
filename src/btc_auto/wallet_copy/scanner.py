from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal

import httpx

from .models import WalletProfile, WalletTrade, utc_now
from .repository import WalletCopyRepository

LOGGER = logging.getLogger(__name__)

_DUNE_API_BASE = "https://api.dune.com/api/v1"


class DuneClient:
    def __init__(self, *, api_key: str, timeout: float = 30.0, max_status_polls: int = 120) -> None:
        self._api_key = str(api_key or "").strip()
        self._timeout = max(float(timeout), 1.0)
        self._max_status_polls = max(int(max_status_polls), 1)

    async def run_query(
        self,
        *,
        query_id: int,
        parameters: dict[str, Any] | None = None,
        poll_interval_sec: float = 5.0,
    ) -> list[dict[str, Any]]:
        if query_id <= 0:
            return []
        execution_id = await self._execute_query(query_id=query_id, parameters=parameters)
        status = await self._wait_until_finished(
            execution_id=execution_id,
            poll_interval_sec=poll_interval_sec,
        )
        if status != "QUERY_STATE_COMPLETED":
            raise RuntimeError(f"Dune query {query_id} finished with status={status}")
        return await self._fetch_results(execution_id=execution_id)

    async def _execute_query(self, *, query_id: int, parameters: dict[str, Any] | None) -> str:
        url = f"{_DUNE_API_BASE}/query/{query_id}/execute"
        payload = {"query_parameters": parameters or {}}
        response = await self._request("POST", url, json=payload)
        execution_id = str(response.get("execution_id") or "").strip()
        if not execution_id:
            raise RuntimeError(f"Dune execute missing execution_id for query {query_id}")
        return execution_id

    async def _wait_until_finished(self, *, execution_id: str, poll_interval_sec: float) -> str:
        url = f"{_DUNE_API_BASE}/execution/{execution_id}/status"
        status = ""
        for _ in range(self._max_status_polls):
            response = await self._request("GET", url)
            state = str(response.get("state") or "").strip().upper()
            if state:
                status = state
            if state in {
                "QUERY_STATE_COMPLETED",
                "QUERY_STATE_FAILED",
                "QUERY_STATE_CANCELLED",
                "QUERY_STATE_EXPIRED",
            }:
                return state
            await asyncio.sleep(max(float(poll_interval_sec), 0.5))
        raise TimeoutError(f"Dune execution {execution_id} did not finish in time")

    async def _fetch_results(self, *, execution_id: str) -> list[dict[str, Any]]:
        url = f"{_DUNE_API_BASE}/execution/{execution_id}/results"
        response = await self._request("GET", url)
        result = response.get("result")
        if not isinstance(result, dict):
            return []
        rows = result.get("rows")
        if not isinstance(rows, list):
            return []
        normalized: list[dict[str, Any]] = []
        for row in rows:
            if isinstance(row, dict):
                normalized.append({str(key): value for key, value in row.items()})
        return normalized

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        headers = {"X-Dune-API-Key": self._api_key}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.request(method.upper(), url, headers=headers, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"Dune API error {response.status_code}: {response.text[:200]}")
        payload = response.json()
        if not isinstance(payload, dict):
            raise RuntimeError("Dune API returned non-object payload")
        return payload


class DuneWalletScanner:
    def __init__(
        self,
        *,
        dune_api_key: str,
        repo: WalletCopyRepository,
        top_traders_query_id: int,
        wallet_trades_query_id: int = 0,
        max_retries: int = 3,
        retry_backoff_sec: float = 2.0,
        now_provider: Callable[[], datetime] | None = None,
        dune_client: DuneClient | None = None,
    ) -> None:
        self._repo = repo
        self._top_traders_query_id = int(top_traders_query_id)
        self._wallet_trades_query_id = int(wallet_trades_query_id)
        self._max_retries = max(int(max_retries), 1)
        self._retry_backoff_sec = max(float(retry_backoff_sec), 0.5)
        self._now_provider = now_provider or utc_now
        self._dune = dune_client or DuneClient(api_key=dune_api_key)

    async def bootstrap(self, *, limit: int = 500) -> int:
        if self._repo.count_wallet_profiles() > 0:
            return 0

        rows = await self._run_query_with_retry(
            query_id=self._top_traders_query_id,
            parameters={"limit": max(int(limit), 1)},
        )
        seeded = 0
        for row in rows:
            profile = self._row_to_wallet_profile(row)
            self._repo.upsert_wallet_profile(profile)
            wallet_trades = await self._fetch_wallet_trade_history(profile.address)
            if wallet_trades:
                self._repo.bulk_insert_wallet_trades(wallet_trades)
            seeded += 1

        LOGGER.info(
            "wallet_copy_bootstrap_complete",
            extra={"rows": len(rows), "seeded": seeded},
        )
        return seeded

    async def daily_rescan(self, *, limit: int = 500) -> list[str]:
        rows = await self._run_query_with_retry(
            query_id=self._top_traders_query_id,
            parameters={"limit": max(int(limit), 1)},
        )
        updated_addresses: list[str] = []
        for row in rows:
            profile = self._row_to_wallet_profile(row)
            self._repo.upsert_wallet_profile(profile)
            updated_addresses.append(profile.address)

        LOGGER.info(
            "wallet_copy_daily_rescan_complete",
            extra={"rows": len(rows), "updated": len(updated_addresses)},
        )
        return updated_addresses

    async def _fetch_wallet_trade_history(self, address: str, *, days: int = 90) -> list[WalletTrade]:
        if self._wallet_trades_query_id <= 0:
            return []
        rows = await self._run_query_with_retry(
            query_id=self._wallet_trades_query_id,
            parameters={
                "wallet_address": address,
                "days": max(int(days), 1),
            },
        )
        trades: list[WalletTrade] = []
        for row in rows:
            trade = self._row_to_wallet_trade(address, row)
            if trade is not None:
                trades.append(trade)
        return trades

    async def _run_query_with_retry(
        self,
        *,
        query_id: int,
        parameters: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        last_error: Exception | None = None
        for attempt in range(1, self._max_retries + 1):
            try:
                started = self._now_provider()
                rows = await self._dune.run_query(
                    query_id=query_id,
                    parameters=parameters,
                )
                duration = (self._now_provider() - started).total_seconds()
                LOGGER.info(
                    "wallet_copy_dune_query_success",
                    extra={
                        "query_id": query_id,
                        "attempt": attempt,
                        "row_count": len(rows),
                        "duration_sec": round(duration, 3),
                    },
                )
                return rows
            except Exception as exc:
                last_error = exc
                LOGGER.warning(
                    "wallet_copy_dune_query_failed",
                    extra={
                        "query_id": query_id,
                        "attempt": attempt,
                        "max_retries": self._max_retries,
                        "error": str(exc),
                    },
                )
                if attempt >= self._max_retries:
                    break
                await asyncio.sleep(self._retry_backoff_sec * attempt)

        raise RuntimeError(
            f"Dune query {query_id} failed after {self._max_retries} attempts"
        ) from last_error

    def _row_to_wallet_profile(self, row: dict[str, Any]) -> WalletProfile:
        now = self._now_provider()
        address = str(
            row.get("maker_address")
            or row.get("wallet_address")
            or row.get("address")
            or ""
        ).strip()
        if not address:
            raise ValueError("Dune row missing wallet address")

        first_seen_at = now - timedelta(days=90)
        return WalletProfile(
            address=address,
            display_name=str(row.get("display_name")) if row.get("display_name") else None,
            win_rate=float(row.get("win_rate") or 0.0),
            roi_90d=float(row.get("roi_90d") or 0.0),
            total_trades=int(row.get("total_trades") or 0),
            avg_position_size_usdc=float(
                row.get("avg_position_size_usdc")
                or row.get("avg_position_size")
                or row.get("avg_trade_size")
                or 0.0
            ),
            sharpe_ratio=float(row.get("sharpe_ratio") or 0.0),
            market_diversity=int(row.get("market_diversity") or 0),
            avg_hold_duration_hours=float(row.get("avg_hold_duration_hours") or 0.0),
            first_seen_at=first_seen_at,
            last_active_at=now,
            score=0.0,
            is_tracked="FALSE",
            is_disqualified=False,
            disqualify_reason=None,
            data_source="dune",
        )

    def _row_to_wallet_trade(self, wallet_address: str, row: dict[str, Any]) -> WalletTrade | None:
        trade_id = str(row.get("trade_id") or row.get("id") or "").strip()
        market_id = str(row.get("market_id") or row.get("condition_id") or "").strip()
        side_raw = str(row.get("side") or "YES").strip().upper()
        side: Literal["YES", "NO"] = "YES" if side_raw == "YES" else "NO"
        if not trade_id or not market_id:
            return None

        opened_at = self._parse_datetime(row.get("opened_at")) or self._now_provider()
        closed_at = self._parse_datetime(row.get("closed_at"))
        outcome = cast_outcome(str(row.get("outcome") or "OPEN").strip().upper())

        entry_price = float(row.get("entry_price") or row.get("price") or 0.0)
        size = float(row.get("size") or row.get("quantity") or 0.0)
        stake_usdc = float(row.get("stake_usdc") or (entry_price * size))

        return WalletTrade(
            id=f"{wallet_address}#{trade_id}",
            wallet_address=wallet_address,
            market_id=market_id,
            side=side,
            entry_price=entry_price,
            exit_price=_optional_float(row.get("exit_price")),
            size=size,
            stake_usdc=stake_usdc,
            outcome=outcome,
            pnl_usdc=_optional_float(row.get("pnl_usdc")),
            opened_at=opened_at,
            closed_at=closed_at,
            data_source="dune",
        )

    @staticmethod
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


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def cast_outcome(value: str) -> Literal["WIN", "LOSS", "OPEN"]:
    if value == "WIN":
        return "WIN"
    if value == "LOSS":
        return "LOSS"
    return "OPEN"
