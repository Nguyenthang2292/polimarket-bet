from __future__ import annotations

import asyncio
from typing import Any

import pytest

from src.btc_auto.realtime_feed import (
    RealtimeFeedConfig,
    RealtimeMarketFeed,
)
from src.btc_auto.orderbook_cache import OrderbookCache


class TestRealtimeMarketFeed:
    def test_disabled_when_websockets_not_available(self) -> None:
        cfg = RealtimeFeedConfig(enabled=False)
        feed = RealtimeMarketFeed(cfg)
        assert feed.is_available() is False

    @pytest.mark.asyncio
    async def test_get_snapshot_returns_none_when_stale(self) -> None:
        cfg = RealtimeFeedConfig(enabled=False, stale_after_sec=0.0, clob_base_url="")
        feed = RealtimeMarketFeed(cfg)
        snap = await feed.get_snapshot("mkt_1", "tok_yes", "tok_no")
        assert snap is None

    @pytest.mark.asyncio
    async def test_get_snapshot_handles_only_one_fresh_book(self) -> None:
        cfg = RealtimeFeedConfig(enabled=False, stale_after_sec=5.0)
        feed = RealtimeMarketFeed(cfg)
        feed.cache.apply_snapshot("tok_yes", bids=[(0.4, 10.0)], asks=[(0.5, 10.0)])

        snap = await feed.get_snapshot("mkt_1", "tok_yes", "tok_no")

        assert snap is not None
        assert snap.best_bid_yes == 0.4
        assert snap.best_ask_yes == 0.5
        assert snap.best_bid_no is None
        assert snap.best_ask_no is None

    def test_cache_staleness(self) -> None:
        cache = OrderbookCache(stale_after_sec=0.0)
        cache.ensure_book("tok_1")
        assert cache.is_fresh("tok_1") is False

    @pytest.mark.asyncio
    async def test_get_snapshot_uses_rest_books_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _Response:
            status_code = 200

            @staticmethod
            def json() -> list[dict[str, Any]]:
                return [
                    {
                        "asset_id": "tok_yes",
                        "bids": [{"price": "0.44", "size": "12.0"}],
                        "asks": [{"price": "0.46", "size": "9.0"}],
                    },
                    {
                        "asset_id": "tok_no",
                        "bids": [{"price": "0.52", "size": "8.0"}],
                        "asks": [{"price": "0.54", "size": "7.0"}],
                    },
                ]

        class _AsyncClient:
            calls: list[tuple[str, Any]] = []

            def __init__(self, *args: Any, **kwargs: Any) -> None:
                _ = (args, kwargs)

            async def __aenter__(self) -> "_AsyncClient":
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
                _ = (exc_type, exc, tb)

            async def post(self, url: str, *, json: Any) -> _Response:
                self.calls.append((url, json))
                return _Response()

        monkeypatch.setattr("src.btc_auto.realtime_feed.httpx.AsyncClient", _AsyncClient)
        feed = RealtimeMarketFeed(RealtimeFeedConfig(enabled=False, stale_after_sec=5.0, clob_base_url="https://clob.test"))

        snap = await feed.get_snapshot("mkt_1", "tok_yes", "tok_no")

        assert snap is not None
        assert snap.best_ask_yes == 0.46
        assert snap.best_ask_no == 0.54
        assert snap.source == "rest"
        assert _AsyncClient.calls == [
            (
                "https://clob.test/books",
                [{"token_id": "tok_yes"}, {"token_id": "tok_no"}],
            )
        ]

    @pytest.mark.asyncio
    async def test_get_snapshot_returns_none_when_rest_fallback_has_no_books(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _Response:
            status_code = 200

            @staticmethod
            def json() -> list[dict[str, Any]]:
                return []

        class _AsyncClient:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                _ = (args, kwargs)

            async def __aenter__(self) -> "_AsyncClient":
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
                _ = (exc_type, exc, tb)

            async def post(self, url: str, *, json: Any) -> _Response:
                _ = (url, json)
                return _Response()

        monkeypatch.setattr("src.btc_auto.realtime_feed.httpx.AsyncClient", _AsyncClient)
        feed = RealtimeMarketFeed(RealtimeFeedConfig(enabled=False, stale_after_sec=5.0, clob_base_url="https://clob.test"))

        snap = await feed.get_snapshot("mkt_1", "tok_yes", "tok_no")

        assert snap is None

    @pytest.mark.asyncio
    async def test_handle_market_channel_book_message_with_dict_levels(self) -> None:
        feed = RealtimeMarketFeed(RealtimeFeedConfig(enabled=False, clob_base_url=""))

        await feed._handle_message(
            {
                "event_type": "book",
                "asset_id": "tok_yes",
                "bids": [{"price": "0.41", "size": "3.0"}],
                "asks": [{"price": "0.43", "size": "2.0"}],
            }
        )

        snap = await feed.get_snapshot("mkt_1", "tok_yes", "tok_no")
        assert snap is not None
        assert snap.best_bid_yes == 0.41
        assert snap.best_ask_yes == 0.43
