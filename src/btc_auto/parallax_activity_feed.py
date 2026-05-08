from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

from src.btc_auto.parallax_models import WalletTradeEvent

_LOGGER = logging.getLogger(__name__)


def _normalize_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        timestamp = value
    elif isinstance(value, (int, float)):
        raw = float(value)
        if raw > 10_000_000_000:
            timestamp = datetime.fromtimestamp(raw / 1000.0, tz=timezone.utc)
        else:
            timestamp = datetime.fromtimestamp(raw, tz=timezone.utc)
    else:
        text = str(value or "").strip()
        if not text:
            timestamp = datetime.now(timezone.utc)
        else:
            try:
                timestamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                timestamp = datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


@dataclass(slots=True)
class _TargetState:
    warm: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ParallaxActivityFeed:
    def __init__(
        self,
        targets: tuple[str, ...] | list[str],
        poll_ms: int,
        data_api_base: str = "https://data-api.polymarket.com",
        dedup_cache_size: int = 5_000,
    ) -> None:
        self._targets = tuple(str(target).strip().lower() for target in targets if str(target).strip())
        self._poll_ms = max(100, int(poll_ms))
        self._base = str(data_api_base).rstrip("/")
        self._dedup_cache_size = max(100, int(dedup_cache_size))
        self._client: httpx.AsyncClient | None = None
        self._seen: set[str] = set()
        self._seen_order: deque[str] = deque()
        self._target_state: dict[str, _TargetState] = {}

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def poll_once(self) -> list[WalletTradeEvent]:
        if not self._targets:
            return []
        events: list[WalletTradeEvent] = []
        for target in self._targets:
            target_events = await self._poll_target(target)
            events.extend(target_events)
        return events

    async def run(self, queue: asyncio.Queue[WalletTradeEvent]) -> None:
        while True:
            for event in await self.poll_once():
                await queue.put(event)
            await asyncio.sleep(self._poll_ms / 1000.0)

    async def _poll_target(self, target: str) -> list[WalletTradeEvent]:
        state = self._target_state.setdefault(target, _TargetState())
        if state.lock.locked():
            return []
        async with state.lock:
            payload = await self._fetch(target)
            if payload is None:
                return []
            events = [event for event in self._normalize_payload(target, payload)]
            if not state.warm:
                for event in events:
                    self._remember(self._event_key(event))
                state.warm = True
                return []
            emitted: list[WalletTradeEvent] = []
            for event in events:
                key = self._event_key(event)
                if key in self._seen:
                    continue
                self._remember(key)
                emitted.append(event)
            return emitted

    async def _fetch(self, target: str) -> list[dict[str, Any]] | dict[str, Any] | None:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        try:
            response = await self._client.get(
                f"{self._base}/trades",
                params={"user": target, "limit": 100, "takerOnly": "false"},
            )
        except Exception as exc:
            _LOGGER.warning("[PARALLAX_FEED] fetch failed for %s: %s", target, exc)
            return None
        if response.status_code != 200:
            return None
        payload = response.json()
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, list):
                return [item for item in data if isinstance(item, dict)]
            return payload
        return None

    def _normalize_payload(
        self,
        target: str,
        payload: list[dict[str, Any]] | dict[str, Any],
    ) -> list[WalletTradeEvent]:
        rows = payload if isinstance(payload, list) else [payload]
        now = datetime.now(timezone.utc)
        normalized: list[WalletTradeEvent] = []
        for raw in rows:
            side = str(raw.get("side") or "").strip().upper()
            if side != "BUY":
                continue
            outcome_raw = str(raw.get("outcome") or "").strip().upper()
            if outcome_raw not in {"YES", "NO"}:
                outcome_index = raw.get("outcomeIndex")
                if str(outcome_index) == "0":
                    outcome_raw = "YES"
                elif str(outcome_index) == "1":
                    outcome_raw = "NO"
            if outcome_raw not in {"YES", "NO"}:
                continue
            try:
                price = float(raw.get("price", 0.0))
                size = float(raw.get("size", 0.0))
            except (TypeError, ValueError):
                continue
            if price <= 0.0 or size <= 0.0:
                continue
            timestamp = _normalize_timestamp(raw.get("timestamp") or raw.get("createdAt") or now)
            age_ms = max(0.0, (now - timestamp).total_seconds() * 1000.0)
            token_id = str(raw.get("asset") or raw.get("token_id") or raw.get("asset_id") or "").strip()
            condition_id = str(raw.get("conditionId") or raw.get("condition_id") or "").strip()
            tx_hash = str(raw.get("transactionHash") or raw.get("txHash") or raw.get("hash") or "").strip()
            slug = str(raw.get("slug") or raw.get("eventSlug") or "").strip() or None
            question = str(raw.get("title") or raw.get("question") or "").strip() or None
            normalized.append(
                WalletTradeEvent(
                    target_wallet=str(raw.get("proxyWallet") or target),
                    token_id=token_id,
                    condition_id=condition_id,
                    side="BUY",
                    outcome=outcome_raw,  # type: ignore[arg-type]
                    price=price,
                    size_shares=size,
                    amount_usdc=price * size,
                    timestamp=timestamp,
                    age_ms=age_ms,
                    tx_hash=tx_hash,
                    slug=slug,
                    question=question,
                    raw=dict(raw),
                )
            )
        return normalized

    def _event_key(self, event: WalletTradeEvent) -> str:
        parts = [event.tx_hash, event.token_id or event.condition_id, event.outcome]
        return "|".join(part for part in parts if part)

    def _remember(self, key: str) -> None:
        if key in self._seen:
            return
        self._seen.add(key)
        self._seen_order.append(key)
        while len(self._seen_order) > self._dedup_cache_size:
            old = self._seen_order.popleft()
            self._seen.discard(old)
