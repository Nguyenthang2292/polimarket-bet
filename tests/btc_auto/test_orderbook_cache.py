from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.btc_auto.orderbook_cache import (
    LocalOrderBook,
    OrderBookLevel,
    OrderbookCache,
    OrderBookSnapshot,
)


class TestLocalOrderBook:
    def test_best_bid_ask(self) -> None:
        book = LocalOrderBook(token_id="tok_1")
        book.apply_snapshot(
            bids=[(0.50, 100.0), (0.49, 200.0)],
            asks=[(0.51, 150.0), (0.52, 80.0)],
        )
        assert book.best_bid is not None
        assert book.best_bid.price == 0.50
        assert book.best_ask is not None
        assert book.best_ask.price == 0.51

    def test_spread(self) -> None:
        book = LocalOrderBook(token_id="tok_1")
        book.apply_snapshot(
            bids=[(0.50, 100.0)],
            asks=[(0.51, 150.0)],
        )
        assert book.spread == pytest.approx(0.01)

    def test_spread_no_depth(self) -> None:
        book = LocalOrderBook(token_id="tok_1")
        assert book.spread is None

    def test_top_depth(self) -> None:
        book = LocalOrderBook(token_id="tok_1")
        book.apply_snapshot(
            bids=[(0.50, 100.0), (0.49, 200.0), (0.48, 300.0)],
            asks=[(0.51, 150.0), (0.52, 80.0)],
        )
        assert book.top_bid_depth(2) == 300.0
        assert book.top_ask_depth(2) == 230.0

    def test_apply_update_add(self) -> None:
        book = LocalOrderBook(token_id="tok_1")
        book.apply_update("buy", 0.48, 50.0)
        assert len(book.bids) == 1
        assert book.bids[0].price == 0.48

    def test_apply_update_remove(self) -> None:
        book = LocalOrderBook(token_id="tok_1")
        book.apply_snapshot(
            bids=[(0.50, 100.0)],
            asks=[(0.51, 150.0)],
        )
        book.apply_update("buy", 0.50, 0.0)
        assert len(book.bids) == 0


class TestOrderbookCache:
    def test_is_fresh(self) -> None:
        cache = OrderbookCache(stale_after_sec=5.0)
        cache.ensure_book("tok_1")
        assert cache.is_fresh("tok_1") is True

    def test_is_not_fresh(self) -> None:
        cache = OrderbookCache(stale_after_sec=0.0)
        cache.ensure_book("tok_1")
        assert cache.is_fresh("tok_1") is False

    def test_get_book_stale_returns_none(self) -> None:
        cache = OrderbookCache(stale_after_sec=0.0)
        cache.ensure_book("tok_1")
        assert cache.get_book("tok_1") is None

    def test_get_snapshot(self) -> None:
        cache = OrderbookCache(stale_after_sec=60.0)
        cache.apply_snapshot("tok_yes", [(0.50, 100.0)], [(0.51, 150.0)])
        cache.apply_snapshot("tok_no", [(0.48, 200.0)], [(0.49, 80.0)])
        snap = cache.get_snapshot("tok_yes", "tok_no")
        assert snap.best_bid_yes == 0.50
        assert snap.best_ask_yes == 0.51
        assert snap.best_bid_no == 0.48
        assert snap.best_ask_no == 0.49
