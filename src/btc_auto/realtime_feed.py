from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, cast

import httpx

try:
    import websockets  # type: ignore[import-not-found,import-untyped]
    _WEBSOCKETS_AVAILABLE = True
except ImportError:
    _WEBSOCKETS_AVAILABLE = False
    websockets = None  # type: ignore[assignment]

from src.btc_auto.orderbook_cache import OrderbookCache

_LOGGER = logging.getLogger(__name__)

WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
CLOB_BASE_URL = "https://clob.polymarket.com"


@dataclass(slots=True)
class RealtimeFeedConfig:
    enabled: bool = False
    ws_url: str = WS_URL
    clob_base_url: str = CLOB_BASE_URL
    rest_timeout_sec: float = 2.0
    max_reconnect_attempts: int = 3
    stale_after_sec: float = 5.0
    subscribe_batch_delay_ms: int = 20


@dataclass(slots=True)
class PriceUpdate:
    token_id: str
    price: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class BookUpdate:
    token_id: str
    bids: list[tuple[float, float]]
    asks: list[tuple[float, float]]
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class RealtimeMarketSnapshot:
    market_id: str
    yes_token: str
    no_token: str
    best_bid_yes: float | None = None
    best_ask_yes: float | None = None
    best_bid_no: float | None = None
    best_ask_no: float | None = None
    top_bid_depth_yes: float = 0.0
    top_ask_depth_yes: float = 0.0
    top_bid_depth_no: float = 0.0
    top_ask_depth_no: float = 0.0
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    source: Literal["websocket", "rest", "market_snapshot"] = "market_snapshot"


class RealtimeMarketFeed:
    def __init__(self, config: Any | None = None) -> None:
        self._config = config or RealtimeFeedConfig()
        self._clob_base = str(getattr(self._config, "clob_base_url", CLOB_BASE_URL) or CLOB_BASE_URL).rstrip("/")
        self._rest_timeout_sec = max(0.2, float(getattr(self._config, "rest_timeout_sec", 2.0) or 2.0))
        self._cache = OrderbookCache(stale_after_sec=self._config.stale_after_sec)
        self._ws: Any | None = None
        self._subscriptions: set[str] = set()
        self._connected = False
        self._connection_failed_permanently = False
        self._reconnect_attempts = 0
        self._running = False
        self._message_task: asyncio.Task[None] | None = None

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def connection_failed_permanently(self) -> bool:
        return self._connection_failed_permanently

    @property
    def cache(self) -> OrderbookCache:
        return self._cache

    def is_available(self) -> bool:
        return _WEBSOCKETS_AVAILABLE and self._config.enabled

    async def start(self) -> None:
        if not self.is_available():
            return
        self._running = True
        self._message_task = asyncio.ensure_future(self._run())

    async def stop(self) -> None:
        self._running = False
        if self._message_task is not None:
            self._message_task.cancel()
            try:
                await self._message_task
            except asyncio.CancelledError:
                pass
            self._message_task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        self._connected = False
        self._subscriptions.clear()

    async def subscribe(self, token_ids: list[str]) -> None:
        if not self._ws or not self._connected:
            return
        for token_id in token_ids:
            if token_id not in self._subscriptions:
                try:
                    await self._ws.send(json.dumps({
                        "type": "subscribe",
                        "channel": "price",
                        "token_id": token_id,
                    }))
                    self._subscriptions.add(token_id)
                    await asyncio.sleep(self._config.subscribe_batch_delay_ms / 1000.0)
                except Exception as exc:
                    _LOGGER.warning("[RTF] subscribe failed token=%s: %s", token_id, exc)

    async def get_snapshot(self, market_id: str, yes_token: str, no_token: str) -> RealtimeMarketSnapshot | None:
        used_rest = False
        if not self.is_fresh(yes_token) or not self.is_fresh(no_token):
            used_rest = await self._refresh_books_from_rest([yes_token, no_token])

        books = [book for book in (self._cache.get_book(yes_token), self._cache.get_book(no_token)) if book is not None]
        if not books:
            return None

        book_snap = self._cache.get_snapshot(yes_token, no_token)
        books = [book for book in (self._cache.get_book(yes_token), self._cache.get_book(no_token)) if book is not None]
        update = max(books, key=lambda book: book.updated_at)
        return RealtimeMarketSnapshot(
            market_id=market_id,
            yes_token=yes_token,
            no_token=no_token,
            best_bid_yes=book_snap.best_bid_yes,
            best_ask_yes=book_snap.best_ask_yes,
            best_bid_no=book_snap.best_bid_no,
            best_ask_no=book_snap.best_ask_no,
            top_bid_depth_yes=book_snap.top_bid_depth_yes,
            top_ask_depth_yes=book_snap.top_ask_depth_yes,
            top_bid_depth_no=book_snap.top_bid_depth_no,
            top_ask_depth_no=book_snap.top_ask_depth_no,
            updated_at=update.updated_at if update else datetime.now(timezone.utc),
            source="rest" if used_rest or not self._connected else "websocket",
        )

    def is_fresh(self, token_id: str) -> bool:
        return self._cache.is_fresh(token_id)

    async def _connect(self) -> bool:
        if not _WEBSOCKETS_AVAILABLE:
            return False
        try:
            self._ws = await websockets.connect(  # type: ignore[attr-defined]
                self._config.ws_url,
                ping_interval=30,
                ping_timeout=10,
                close_timeout=5,
                open_timeout=10,
            )
            self._reconnect_attempts = 0
            self._connected = True
            self._connection_failed_permanently = False
            _LOGGER.info("[RTF] connected")
            return True
        except Exception as exc:
            _LOGGER.warning("[RTF] connect failed: %s", exc)
            self._connected = False
            return False

    async def _reconnect(self) -> bool:
        self._reconnect_attempts += 1
        if self._reconnect_attempts > self._config.max_reconnect_attempts:
            self._connection_failed_permanently = True
            _LOGGER.warning("[RTF] max reconnects — REST-only fallback active")
            self._connected = False
            return False
        wait = min(10.0, 2.0 ** self._reconnect_attempts)
        _LOGGER.info("[RTF] reconnecting in %.1fs (attempt %d/%d)", wait, self._reconnect_attempts, self._config.max_reconnect_attempts)
        await asyncio.sleep(wait)
        ok = await self._connect()
        if ok:
            for token_id in list(self._subscriptions):
                try:
                    await self._ws.send(json.dumps({  # type: ignore[union-attr]
                        "type": "subscribe",
                        "channel": "price",
                        "token_id": token_id,
                    }))
                except Exception:
                    pass
        return ok

    async def _run(self) -> None:
        while self._running:
            if not self._connected and not self._connection_failed_permanently:
                await self._connect()
                if not self._connected:
                    await asyncio.sleep(1.0)
                    continue
            if self._connected and self._ws is not None:
                try:
                    async for raw in self._ws:
                        if not self._running:
                            break
                        try:
                            msg = json.loads(raw)
                            await self._handle_message(msg)
                        except json.JSONDecodeError:
                            _LOGGER.debug("[RTF] non-JSON message received")
                        except Exception as exc:
                            _LOGGER.warning("[RTF] message handling error: %s", exc)
                except Exception as exc:
                    _LOGGER.warning("[RTF] connection lost: %s", exc)
                    self._connected = False
                    self._ws = None
                    if self._running:
                        await self._reconnect()
            else:
                await asyncio.sleep(0.5)

    async def _handle_message(self, msg: dict) -> None:
        msg_type = str(msg.get("type") or msg.get("event_type") or "")
        if msg_type in {"price_update", "price_change"}:
            token_id = str(msg.get("token_id") or msg.get("asset_id") or "")
            price = float(msg.get("price", 0))
            if token_id and price > 0:
                self._cache.apply_price_update(token_id, price)
        elif msg_type in {"book_snapshot", "book"}:
            token_id = str(msg.get("token_id") or msg.get("asset_id") or "")
            bids_raw = msg.get("bids") or []
            asks_raw = msg.get("asks") or []
            bids = self._extract_book_levels(bids_raw)
            asks = self._extract_book_levels(asks_raw)
            if token_id:
                self._cache.apply_snapshot(token_id, bids, asks)

    async def _refresh_books_from_rest(self, token_ids: list[str]) -> bool:
        if not self._clob_base:
            return False

        tokens: list[str] = []
        seen: set[str] = set()
        for token_id in token_ids:
            token = str(token_id or "").strip()
            if not token or token in seen:
                continue
            seen.add(token)
            tokens.append(token)
        if not tokens:
            return False

        try:
            async with httpx.AsyncClient(timeout=self._rest_timeout_sec) as client:
                response = await client.post(
                    f"{self._clob_base}/books",
                    json=[{"token_id": token} for token in tokens],
                )
            if response.status_code != 200:
                return False
            payload = response.json()
        except Exception:
            return False

        rows: list[object]
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, dict):
            data = payload.get("data")
            rows = data if isinstance(data, list) else []
        else:
            rows = []

        token_set = set(tokens)
        updated = False
        for row in rows:
            if not isinstance(row, dict):
                continue
            token = str(row.get("asset_id") or row.get("token_id") or row.get("assetId") or "").strip()
            if not token or token not in token_set:
                continue
            bids = self._extract_book_levels(row.get("bids"))
            asks = self._extract_book_levels(row.get("asks"))
            if not bids and not asks:
                continue
            self._cache.apply_snapshot(token, bids, asks)
            updated = True
        return updated

    @staticmethod
    def _extract_book_levels(levels: object) -> list[tuple[float, float]]:
        if not isinstance(levels, list):
            return []

        parsed: list[tuple[float, float]] = []
        for level in levels:
            price_raw: object | None = None
            size_raw: object | None = None
            if isinstance(level, dict):
                price_raw = level.get("price")
                size_raw = level.get("size")
            elif isinstance(level, (list, tuple)) and len(level) >= 2:
                price_raw = level[0]
                size_raw = level[1]
            if price_raw is None or size_raw is None:
                continue
            try:
                price = float(cast(Any, price_raw))
                size = float(cast(Any, size_raw))
            except (TypeError, ValueError):
                continue
            if price <= 0.0 or size <= 0.0:
                continue
            parsed.append((price, size))
        return parsed
