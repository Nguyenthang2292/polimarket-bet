from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import threading
from typing import Any

import httpx
import structlog

from src.execution.wallet_position_provider import (
    WalletPosition,
    WalletQuote,
    _chunked,
    _parse_books_payload,
)

logger = structlog.get_logger()

_DATA_API_HOST = "https://data-api.polymarket.com"
_DEFAULT_SIZE_THRESHOLD = 0.01
_DEFAULT_QUOTE_TIMEOUT = 8.0
_DEFAULT_QUOTE_STALE_SECONDS = 10.0
_DEFAULT_QUOTE_BATCH_SIZE = 50


class PositionsApiProvider:
    """Fetch open positions from Polymarket data-api /positions endpoint.

    Uses ``data-api.polymarket.com/positions`` as the authoritative source.
    This correctly handles market resolutions — unlike CLOB fill reconstruction,
    which cannot account for positions settled on-chain without a SELL fill.

    Enriches results with live orderbook quotes from the CLOB /books endpoint
    for accurate bid prices used in TP trigger calculation.
    """

    def __init__(
        self,
        *,
        user_address: str,
        clob_host: str,
        size_threshold: float = _DEFAULT_SIZE_THRESHOLD,
        quote_timeout: float = _DEFAULT_QUOTE_TIMEOUT,
        quote_stale_seconds: float = _DEFAULT_QUOTE_STALE_SECONDS,
        quote_batch_size: int = _DEFAULT_QUOTE_BATCH_SIZE,
    ) -> None:
        self._user_address = str(user_address or "").strip()
        self._clob_host = str(clob_host or "").rstrip("/")
        self._size_threshold = max(float(size_threshold), 0.0)
        self._quote_timeout = max(float(quote_timeout), 0.1)
        self._quote_stale_seconds = max(float(quote_stale_seconds), 1.0)
        self._quote_batch_size = max(int(quote_batch_size), 1)

        self._lock = threading.RLock()
        self._quote_cache: dict[str, WalletQuote] = {}
        self._cached_positions: list[WalletPosition] = []
        self._last_sync_at: datetime | None = None
        self._last_sync_error: str | None = None

    @property
    def last_sync_error(self) -> str | None:
        return self._last_sync_error

    @property
    def last_sync_at(self) -> datetime | None:
        return self._last_sync_at

    def get_cached_positions(self) -> list[WalletPosition]:
        with self._lock:
            return [replace(p) for p in self._cached_positions]

    def sync_positions(self) -> list[WalletPosition]:
        base_positions = self._fetch_positions()
        quotes = self._fetch_quotes_batch([p.token_id for p in base_positions])
        positions = self._attach_quotes(base_positions, quotes)

        with self._lock:
            self._cached_positions = [replace(p) for p in positions]
            self._last_sync_at = datetime.now(timezone.utc)

        return positions

    # ------------------------------------------------------------------
    # Positions fetching
    # ------------------------------------------------------------------

    def _fetch_positions(self) -> list[WalletPosition]:
        if not self._user_address:
            logger.warning("positions_api_provider.no_user_address")
            return []

        params: dict[str, Any] = {"user": self._user_address}
        if self._size_threshold > 0:
            params["sizeThreshold"] = str(self._size_threshold)

        try:
            resp = httpx.get(
                f"{_DATA_API_HOST}/positions",
                params=params,
                timeout=self._quote_timeout,
            )
        except Exception as exc:
            self._last_sync_error = str(exc)
            logger.warning("positions_api_provider.fetch_failed", error=str(exc))
            return []

        if resp.status_code != 200:
            self._last_sync_error = f"HTTP {resp.status_code}"
            logger.warning(
                "positions_api_provider.fetch_error",
                status=resp.status_code,
                body=resp.text[:200],
            )
            return []

        try:
            data = resp.json()
        except Exception as exc:
            self._last_sync_error = str(exc)
            logger.warning("positions_api_provider.parse_failed", error=str(exc))
            return []

        if not isinstance(data, list):
            self._last_sync_error = f"unexpected response type: {type(data).__name__}"
            return []

        positions: list[WalletPosition] = []
        for item in data:
            position = self._parse_position(item)
            if position is not None:
                positions.append(position)

        self._last_sync_error = None
        logger.debug("positions_api_provider.fetched", count=len(positions))
        return positions

    def _parse_position(self, item: Any) -> WalletPosition | None:
        if not isinstance(item, dict):
            return None

        token_id = str(item.get("asset", "") or "").strip()
        if not token_id:
            return None

        size = _parse_float(item.get("size"))
        if size is None or size <= 0:
            return None

        avg_price = _parse_float(item.get("avgPrice")) or 0.0

        # initialValue = net_qty × avg_entry_price (Polymarket's "Traded" column)
        initial_value = _parse_float(item.get("initialValue"))
        if initial_value is None or initial_value <= 0:
            initial_value = size * avg_price
        if initial_value <= 0:
            return None

        total_bought = _parse_float(item.get("totalBought")) or size
        total_sell_qty = max(total_bought - size, 0.0)

        # curPrice from the positions API can be stale; will be overwritten by
        # live orderbook quote when available.
        cur_price = _parse_float(item.get("curPrice"))

        condition_id = _str_or_none(item.get("conditionId"))
        outcome = _str_or_none(item.get("outcome"))
        title = _str_or_none(item.get("title"))

        return WalletPosition(
            token_id=token_id,
            market_id=condition_id,
            condition_id=condition_id,
            outcome=outcome,
            question=title,
            net_qty=size,
            total_buy_qty=total_bought,
            total_sell_qty=total_sell_qty,
            avg_entry_price=avg_price,
            cost_usdc=initial_value,
            mark_price=cur_price,
            quote_is_stale=True,  # marked fresh only after orderbook quote attached
        )

    # ------------------------------------------------------------------
    # Quote fetching (same approach as WalletPositionProvider)
    # ------------------------------------------------------------------

    def _fetch_quotes_batch(self, token_ids: list[str]) -> dict[str, WalletQuote]:
        if not token_ids or not self._clob_host:
            return {}

        quotes: dict[str, WalletQuote] = {}
        for batch in _chunked(token_ids, self._quote_batch_size):
            payload = [{"token_id": tid} for tid in batch]
            try:
                resp = httpx.post(
                    f"{self._clob_host}/books",
                    json=payload,
                    timeout=self._quote_timeout,
                )
            except Exception as exc:
                logger.warning(
                    "positions_api_provider.fetch_quotes_failed",
                    error=str(exc),
                    token_count=len(batch),
                )
                continue

            if resp.status_code != 200:
                logger.warning(
                    "positions_api_provider.fetch_quotes_error",
                    status=resp.status_code,
                    token_count=len(batch),
                )
                continue

            try:
                body = resp.json()
            except Exception as exc:
                logger.warning("positions_api_provider.fetch_quotes_parse_failed", error=str(exc))
                continue

            for quote in _parse_books_payload(body):
                quotes[quote.token_id] = quote

        if quotes:
            with self._lock:
                for tid, q in quotes.items():
                    self._quote_cache[tid] = q

        return quotes

    def _attach_quotes(
        self,
        positions: list[WalletPosition],
        quotes: dict[str, WalletQuote],
    ) -> list[WalletPosition]:
        now = datetime.now(timezone.utc)
        with self._lock:
            cached = dict(self._quote_cache)

        enriched: list[WalletPosition] = []
        for pos in positions:
            quote = quotes.get(pos.token_id)
            used_cache = False
            if quote is None:
                cached_q = cached.get(pos.token_id)
                if cached_q is not None:
                    quote = replace(cached_q, source="cache")
                    used_cache = True

            if quote is None:
                enriched.append(replace(pos, quote_is_stale=True, quote_age_seconds=None))
                continue

            age_seconds: float | None = None
            if quote.timestamp is not None:
                age_seconds = max((now - quote.timestamp).total_seconds(), 0.0)

            is_stale = (
                quote.mark_price is None
                or age_seconds is None
                or age_seconds > self._quote_stale_seconds
                or used_cache
            )

            enriched.append(
                replace(
                    pos,
                    mark_price=quote.mark_price,
                    best_bid=quote.best_bid,
                    best_ask=quote.best_ask,
                    quote_timestamp=quote.timestamp,
                    quote_age_seconds=age_seconds,
                    quote_is_stale=is_stale,
                )
            )
        return enriched


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None
