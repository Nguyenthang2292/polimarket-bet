from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class OrderBookLevel:
    price: float
    size: float


@dataclass(slots=True)
class LocalOrderBook:
    token_id: str
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def best_bid(self) -> OrderBookLevel | None:
        return self.bids[0] if self.bids else None

    @property
    def best_ask(self) -> OrderBookLevel | None:
        return self.asks[0] if self.asks else None

    @property
    def spread(self) -> float | None:
        b = self.best_bid
        a = self.best_ask
        if b is not None and a is not None:
            return a.price - b.price
        return None

    def top_bid_depth(self, count: int = 3) -> float:
        return sum(level.size for level in self.bids[:count])

    def top_ask_depth(self, count: int = 3) -> float:
        return sum(level.size for level in self.asks[:count])

    def apply_snapshot(self, bids: list[tuple[float, float]], asks: list[tuple[float, float]]) -> None:
        self.bids = [OrderBookLevel(price=b[0], size=b[1]) for b in sorted(bids, key=lambda x: x[0], reverse=True)]
        self.asks = [OrderBookLevel(price=a[0], size=a[1]) for a in sorted(asks, key=lambda x: x[0])]
        self.updated_at = datetime.now(timezone.utc)

    def apply_update(self, side: str, price: float, size: float) -> None:
        target = self.bids if side == "buy" else self.asks
        reverse = True if side == "buy" else False
        existing = next((level for level in target if level.price == price), None)
        if existing is not None:
            existing.size = size
            if existing.size <= 0:
                target.remove(existing)
        elif size > 0:
            target.append(OrderBookLevel(price=price, size=size))
        target.sort(key=lambda x: x.price, reverse=reverse)
        self.updated_at = datetime.now(timezone.utc)


@dataclass(slots=True)
class OrderBookSnapshot:
    best_bid_yes: float | None = None
    best_ask_yes: float | None = None
    best_bid_no: float | None = None
    best_ask_no: float | None = None
    top_bid_depth_yes: float = 0.0
    top_ask_depth_yes: float = 0.0
    top_bid_depth_no: float = 0.0
    top_ask_depth_no: float = 0.0
    spread_yes: float | None = None
    spread_no: float | None = None


class OrderbookCache:
    def __init__(self, stale_after_sec: float = 5.0) -> None:
        self._books: dict[str, LocalOrderBook] = {}
        self._stale_after_sec = stale_after_sec

    def get_book(self, token_id: str) -> LocalOrderBook | None:
        book = self._books.get(token_id)
        if book is None:
            return None
        if not self.is_fresh(token_id):
            return None
        return book

    def ensure_book(self, token_id: str) -> LocalOrderBook:
        if token_id not in self._books:
            self._books[token_id] = LocalOrderBook(token_id=token_id)
        return self._books[token_id]

    def is_fresh(self, token_id: str) -> bool:
        book = self._books.get(token_id)
        if book is None:
            return False
        age = (datetime.now(timezone.utc) - book.updated_at).total_seconds()
        return age < self._stale_after_sec

    def apply_snapshot(self, token_id: str, bids: list[tuple[float, float]], asks: list[tuple[float, float]]) -> None:
        book = self.ensure_book(token_id)
        book.apply_snapshot(bids, asks)

    def apply_price_update(self, token_id: str, price: float) -> None:
        book = self.ensure_book(token_id)
        book.updated_at = datetime.now(timezone.utc)

    def get_snapshot(self, yes_token: str, no_token: str) -> OrderBookSnapshot:
        snap = OrderBookSnapshot()
        yes_book = self.get_book(yes_token)
        no_book = self.get_book(no_token)
        if yes_book is not None:
            snap.best_bid_yes = yes_book.best_bid.price if yes_book.best_bid else None
            snap.best_ask_yes = yes_book.best_ask.price if yes_book.best_ask else None
            snap.top_bid_depth_yes = yes_book.top_bid_depth()
            snap.top_ask_depth_yes = yes_book.top_ask_depth()
            snap.spread_yes = yes_book.spread
        if no_book is not None:
            snap.best_bid_no = no_book.best_bid.price if no_book.best_bid else None
            snap.best_ask_no = no_book.best_ask.price if no_book.best_ask else None
            snap.top_bid_depth_no = no_book.top_bid_depth()
            snap.top_ask_depth_no = no_book.top_ask_depth()
            snap.spread_no = no_book.spread
        return snap
