from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import threading
from typing import Any, Protocol

import httpx
import structlog

logger = structlog.get_logger()

_DEFAULT_TIMEOUT_SECONDS = 8.0
_DEFAULT_QUOTE_STALE_SECONDS = 10.0
_DEFAULT_DUST_QTY = 1e-6
_DEFAULT_QUOTE_BATCH_SIZE = 50


class TradesReaderLike(Protocol):
    def fetch_trades(self) -> list[dict[str, Any]]: ...


@dataclass(slots=True)
class WalletQuote:
    token_id: str
    mark_price: float | None
    best_bid: float | None
    best_ask: float | None
    timestamp: datetime | None
    source: str = "books"


@dataclass(slots=True)
class WalletPosition:
    token_id: str
    market_id: str | None
    condition_id: str | None
    outcome: str | None
    question: str | None
    net_qty: float
    total_buy_qty: float
    avg_entry_price: float
    cost_usdc: float
    total_sell_qty: float = 0.0
    mark_price: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    quote_timestamp: datetime | None = None
    quote_age_seconds: float | None = None
    quote_is_stale: bool = True

    @property
    def current_value_usdc(self) -> float | None:
        if self.mark_price is None:
            return None
        return self.mark_price * self.net_qty

    def to_event_payload(self) -> dict[str, Any]:
        return {
            "token_id": self.token_id,
            "market_id": self.market_id,
            "condition_id": self.condition_id,
            "outcome": self.outcome,
            "question": self.question,
            "net_qty": self.net_qty,
            "total_buy_qty": self.total_buy_qty,
            "total_sell_qty": self.total_sell_qty,
            "avg_entry_price": self.avg_entry_price,
            "cost_usdc": self.cost_usdc,
            "mark_price": self.mark_price,
            "best_bid": self.best_bid,
            "best_ask": self.best_ask,
            "current_value_usdc": self.current_value_usdc,
            "quote_timestamp": self.quote_timestamp.isoformat() if self.quote_timestamp is not None else None,
            "quote_age_seconds": self.quote_age_seconds,
            "quote_is_stale": self.quote_is_stale,
        }


@dataclass(slots=True)
class _NormalizedTrade:
    cache_id: str
    trade_id: str | None
    numeric_trade_id: int | None
    token_id: str
    side: str
    size: float
    price: float
    sort_key: tuple[int, float]
    market_id: str | None
    condition_id: str | None
    outcome: str | None
    question: str | None
    trade_time: datetime | None


@dataclass(slots=True)
class _PositionAccumulator:
    token_id: str
    market_id: str | None = None
    condition_id: str | None = None
    outcome: str | None = None
    question: str | None = None
    total_buy_qty: float = 0.0
    total_sell_qty: float = 0.0
    total_buy_notional: float = 0.0
    net_qty: float = 0.0
    cost_usdc: float = 0.0

    def apply_trade(self, trade: _NormalizedTrade) -> None:
        self.market_id = self.market_id or trade.market_id
        self.condition_id = self.condition_id or trade.condition_id
        self.outcome = self.outcome or trade.outcome
        self.question = self.question or trade.question

        if trade.side == "BUY":
            notional = trade.size * trade.price
            self.total_buy_qty += trade.size
            self.total_buy_notional += notional
            self.net_qty += trade.size
            self.cost_usdc += notional
            return

        if trade.side != "SELL":
            return

        if self.net_qty <= 0:
            self.net_qty = 0.0
            self.cost_usdc = 0.0
            return

        qty_before = self.net_qty
        reduce_qty = min(trade.size, qty_before)
        self.total_sell_qty += reduce_qty
        net_qty_new = max(qty_before - reduce_qty, 0.0)
        avg_entry = self.total_buy_notional / self.total_buy_qty if self.total_buy_qty > 0 else 0.0
        self.cost_usdc = net_qty_new * avg_entry
        self.net_qty = net_qty_new

    def build_position(self, *, dust_qty: float) -> WalletPosition | None:
        if self.total_buy_qty <= 0:
            return None
        if self.net_qty <= dust_qty:
            return None

        avg_entry = self.total_buy_notional / self.total_buy_qty if self.total_buy_qty > 0 else 0.0
        cost_usdc = self.cost_usdc
        if cost_usdc <= 0 and avg_entry > 0:
            cost_usdc = avg_entry * self.net_qty
        if cost_usdc <= 0:
            return None

        return WalletPosition(
            token_id=self.token_id,
            market_id=self.market_id,
            condition_id=self.condition_id,
            outcome=self.outcome,
            question=self.question,
            net_qty=self.net_qty,
            total_buy_qty=self.total_buy_qty,
            total_sell_qty=self.total_sell_qty,
            avg_entry_price=avg_entry,
            cost_usdc=cost_usdc,
        )


class WalletPositionProvider:
    """Reconstruct wallet token positions from CLOB trades with quote snapshots."""

    def __init__(
        self,
        *,
        trades_reader: TradesReaderLike | None,
        host: str,
        quote_timeout: float = _DEFAULT_TIMEOUT_SECONDS,
        quote_stale_seconds: float = _DEFAULT_QUOTE_STALE_SECONDS,
        dust_qty: float = _DEFAULT_DUST_QTY,
        quote_batch_size: int = _DEFAULT_QUOTE_BATCH_SIZE,
    ) -> None:
        self._trades_reader = trades_reader
        self._host = str(host or "").rstrip("/")
        self._quote_timeout = max(float(quote_timeout), 0.1)
        self._quote_stale_seconds = max(float(quote_stale_seconds), 1.0)
        self._dust_qty = max(float(dust_qty), 0.0)
        self._quote_batch_size = max(int(quote_batch_size), 1)

        self._lock = threading.RLock()
        self._accumulators: dict[str, _PositionAccumulator] = {}
        self._seen_trade_ids: set[str] = set()
        self._last_seen_trade_id: str | None = None
        self._last_seen_trade_numeric_id: int | None = None
        self._cached_positions: list[WalletPosition] = []
        self._quote_cache: dict[str, WalletQuote] = {}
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
            return [replace(position) for position in self._cached_positions]

    def sync_positions(self) -> list[WalletPosition]:
        # Reset at the start of each attempt so a previous error does not persist
        # into a successful cycle. _fetch_trades() will set _last_sync_error on
        # failure; if the fetch succeeds, it leaves _last_sync_error as None.
        self._last_sync_error = None
        trades = self._fetch_trades()
        normalized = self._normalize_trades(trades)

        with self._lock:
            self._apply_trade_delta(normalized)
            base_positions = self._build_positions_without_quotes()

        quotes = self._fetch_quotes_batch([position.token_id for position in base_positions])
        positions_with_quotes = self._attach_quotes(base_positions, quotes)

        with self._lock:
            self._cached_positions = [replace(position) for position in positions_with_quotes]
            self._last_sync_at = datetime.now(timezone.utc)
            # _last_sync_error is intentionally NOT cleared here; it is managed
            # entirely by _fetch_trades() so callers can reliably inspect it
            # after sync_positions() returns.
        return positions_with_quotes

    def _fetch_trades(self) -> list[dict[str, Any]]:
        if self._trades_reader is None:
            return []
        try:
            rows = self._trades_reader.fetch_trades()
        except Exception as exc:
            self._last_sync_error = str(exc)
            logger.warning("wallet_position_provider.fetch_trades_failed", error=str(exc))
            return []
        if not isinstance(rows, list):
            return []
        normalized_rows: list[dict[str, Any]] = []
        for row in rows:
            if isinstance(row, dict):
                normalized_rows.append(dict(row))
        return normalized_rows

    def _normalize_trades(self, trades: list[dict[str, Any]]) -> list[_NormalizedTrade]:
        normalized: list[_NormalizedTrade] = []
        for index, trade in enumerate(trades):
            token_id = _extract_string(trade, ("token_id", "asset_id", "clob_token_id"))
            side = _normalize_side(_extract_string(trade, ("side",)))
            size = _extract_float(trade, ("size", "filled_size", "amount", "qty", "quantity"))
            price = _extract_float(trade, ("price", "executed_price", "avg_price"))
            if not token_id or side is None or size is None or price is None:
                continue
            if size <= 0 or price <= 0:
                continue

            trade_time = _extract_datetime(trade, ("timestamp", "created_at", "updated_at", "time", "match_time"))
            trade_id = _extract_string(trade, ("id", "trade_id", "tradeId", "tid"))
            numeric_id = _extract_numeric_id(trade_id)
            sort_key = _build_trade_sort_key(trade=trade, fallback_index=index, trade_time=trade_time)
            cache_id = _extract_trade_cache_id(trade, token_id=token_id, side=side, size=size, price=price, trade_time=trade_time)

            normalized.append(
                _NormalizedTrade(
                    cache_id=cache_id,
                    trade_id=trade_id,
                    numeric_trade_id=numeric_id,
                    token_id=token_id,
                    side=side,
                    size=size,
                    price=price,
                    sort_key=sort_key,
                    market_id=_extract_string(trade, ("market_id", "marketId")),
                    condition_id=_extract_string(trade, ("condition_id", "conditionId")),
                    outcome=_extract_string(trade, ("outcome", "outcome_name", "token_outcome")),
                    question=_extract_string(trade, ("question", "market_question", "title")),
                    trade_time=trade_time,
                )
            )

        normalized.sort(key=lambda item: item.sort_key)
        return normalized

    def _apply_trade_delta(self, trades: list[_NormalizedTrade]) -> None:
        if not trades:
            return
        if not self._accumulators:
            self._rebuild_from_scratch(trades)
            return

        last_seen_numeric = self._last_seen_trade_numeric_id
        candidates = trades
        if last_seen_numeric is not None:
            candidates = [
                trade
                for trade in trades
                if trade.numeric_trade_id is None or trade.numeric_trade_id > last_seen_numeric
            ]

        new_trades = [trade for trade in candidates if trade.cache_id not in self._seen_trade_ids]
        if not new_trades:
            return
        for trade in new_trades:
            accumulator = self._accumulators.get(trade.token_id)
            if accumulator is None:
                accumulator = _PositionAccumulator(token_id=trade.token_id)
                self._accumulators[trade.token_id] = accumulator
            accumulator.apply_trade(trade)
            self._seen_trade_ids.add(trade.cache_id)

            if trade.numeric_trade_id is not None:
                current_numeric: int | None = self._last_seen_trade_numeric_id
                if current_numeric is None or trade.numeric_trade_id > current_numeric:
                    self._last_seen_trade_numeric_id = trade.numeric_trade_id
                    self._last_seen_trade_id = trade.trade_id

    def _rebuild_from_scratch(self, trades: list[_NormalizedTrade]) -> None:
        self._accumulators = {}
        self._seen_trade_ids = set()
        self._last_seen_trade_id = None
        self._last_seen_trade_numeric_id = None
        for trade in trades:
            accumulator = self._accumulators.get(trade.token_id)
            if accumulator is None:
                accumulator = _PositionAccumulator(token_id=trade.token_id)
                self._accumulators[trade.token_id] = accumulator
            accumulator.apply_trade(trade)
            self._seen_trade_ids.add(trade.cache_id)
            if trade.numeric_trade_id is not None:
                current_numeric: int | None = self._last_seen_trade_numeric_id
                if current_numeric is None or trade.numeric_trade_id > current_numeric:
                    self._last_seen_trade_numeric_id = trade.numeric_trade_id
                    self._last_seen_trade_id = trade.trade_id

    def _build_positions_without_quotes(self) -> list[WalletPosition]:
        positions: list[WalletPosition] = []
        for accumulator in self._accumulators.values():
            position = accumulator.build_position(dust_qty=self._dust_qty)
            if position is None:
                continue
            positions.append(position)
        positions.sort(key=lambda item: item.token_id)
        return positions

    def _fetch_quotes_batch(self, token_ids: list[str]) -> dict[str, WalletQuote]:
        if not token_ids:
            return {}
        if not self._host:
            return {}

        quotes: dict[str, WalletQuote] = {}
        for batch in _chunked(token_ids, self._quote_batch_size):
            request_payload = [{"token_id": token_id} for token_id in batch]
            try:
                response = httpx.post(
                    f"{self._host}/books",
                    json=request_payload,
                    timeout=self._quote_timeout,
                )
            except Exception as exc:
                logger.warning("wallet_position_provider.fetch_quotes_failed", error=str(exc), token_count=len(batch))
                continue

            if response.status_code != 200:
                logger.warning(
                    "wallet_position_provider.fetch_quotes_error",
                    status=response.status_code,
                    token_count=len(batch),
                )
                continue

            try:
                payload = response.json()
            except Exception as exc:
                logger.warning("wallet_position_provider.fetch_quotes_parse_failed", error=str(exc))
                continue

            for quote in _parse_books_payload(payload):
                quotes[quote.token_id] = quote

        if quotes:
            with self._lock:
                for token_id, quote in quotes.items():
                    self._quote_cache[token_id] = quote
        return quotes

    def _attach_quotes(self, positions: list[WalletPosition], quotes: dict[str, WalletQuote]) -> list[WalletPosition]:
        now = datetime.now(timezone.utc)
        with self._lock:
            cached_quotes = dict(self._quote_cache)
        enriched: list[WalletPosition] = []
        for position in positions:
            quote = quotes.get(position.token_id)
            used_cache = False
            if quote is None:
                cached = cached_quotes.get(position.token_id)
                if cached is not None:
                    quote = replace(cached, source="cache")
                    used_cache = True
            if quote is None:
                enriched.append(
                    replace(
                        position,
                        quote_is_stale=True,
                        quote_age_seconds=None,
                    )
                )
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
                    position,
                    mark_price=quote.mark_price,
                    best_bid=quote.best_bid,
                    best_ask=quote.best_ask,
                    quote_timestamp=quote.timestamp,
                    quote_age_seconds=age_seconds,
                    quote_is_stale=is_stale,
                )
            )
        return enriched


def _parse_books_payload(payload: Any) -> list[WalletQuote]:
    rows: list[Any]
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        candidate = payload.get("data")
        rows = candidate if isinstance(candidate, list) else []
    else:
        rows = []

    parsed: list[WalletQuote] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        token_id = _extract_string(row, ("asset_id", "token_id", "assetId"))
        if not token_id:
            continue
        bids = row.get("bids")
        asks = row.get("asks")
        best_bid = _extract_best_bid_price(bids)
        best_ask = _extract_best_ask_price(asks)
        last_trade = _extract_float(row, ("last_trade_price", "lastTradePrice"))
        mark_price = best_bid if best_bid is not None else last_trade
        timestamp = _extract_datetime(row, ("timestamp", "updated_at", "updatedAt"))
        parsed.append(
            WalletQuote(
                token_id=token_id,
                mark_price=mark_price,
                best_bid=best_bid,
                best_ask=best_ask,
                timestamp=timestamp,
            )
        )
    return parsed


def _extract_best_bid_price(raw_orders: Any) -> float | None:
    prices = _extract_book_prices(raw_orders)
    return max(prices) if prices else None


def _extract_best_ask_price(raw_orders: Any) -> float | None:
    prices = _extract_book_prices(raw_orders)
    return min(prices) if prices else None


def _extract_book_prices(raw_orders: Any) -> list[float]:
    if not isinstance(raw_orders, list) or not raw_orders:
        return []
    prices: list[float] = []
    for item in raw_orders:
        if isinstance(item, dict):
            price = _extract_float(item, ("price",))
        else:
            price = _extract_float({"price": item}, ("price",))
        if price is None:
            continue
        prices.append(price)
    return prices


def _build_trade_sort_key(*, trade: dict[str, Any], fallback_index: int, trade_time: datetime | None) -> tuple[int, float]:
    trade_id = _extract_string(trade, ("id", "trade_id", "tradeId", "tid"))
    numeric_id = _extract_numeric_id(trade_id)
    if numeric_id is not None:
        return (0, float(numeric_id))
    if trade_time is not None:
        return (1, trade_time.timestamp())
    return (2, float(fallback_index))


def _extract_trade_cache_id(
    trade: dict[str, Any],
    *,
    token_id: str,
    side: str,
    size: float,
    price: float,
    trade_time: datetime | None,
) -> str:
    trade_id = _extract_string(trade, ("id", "trade_id", "tradeId", "tid"))
    if trade_id:
        return f"id:{trade_id}"
    fingerprint_source = f"{token_id}|{side}|{size:.12f}|{price:.12f}|{trade_time.isoformat() if trade_time else ''}"
    digest = hashlib.sha1(fingerprint_source.encode("utf-8"), usedforsecurity=False).hexdigest()
    return f"fp:{digest}"


def _extract_numeric_id(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _extract_string(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _normalize_side(value: str | None) -> str | None:
    if not value:
        return None
    upper = value.strip().upper()
    if upper in {"BUY", "B"}:
        return "BUY"
    if upper in {"SELL", "S"}:
        return "SELL"
    return None


def _extract_float(payload: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = payload.get(key)
        if value is None or isinstance(value, bool):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _extract_datetime(payload: dict[str, Any], keys: tuple[str, ...]) -> datetime | None:
    for key in keys:
        value = payload.get(key)
        parsed = _parse_datetime(value)
        if parsed is not None:
            return parsed
    return None


def _parse_datetime(value: Any) -> datetime | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 1_000_000_000_000:
            timestamp /= 1000.0
        try:
            return datetime.fromtimestamp(timestamp, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.isdigit():
            return _parse_datetime(float(text))
        try:
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def _chunked(values: list[str], size: int) -> list[list[str]]:
    batches: list[list[str]] = []
    for index in range(0, len(values), size):
        batches.append(values[index : index + size])
    return batches

