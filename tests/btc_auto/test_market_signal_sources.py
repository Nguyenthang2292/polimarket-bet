from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from src.btc_auto.market_signal_sources import DeribitSource, FearGreedSource, OrderBookSource


class _Response:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _OrderBookClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.get_calls: list[tuple[str, dict[str, Any] | None]] = []
        self.post_called = False

    async def get(self, url: str, *, params: dict[str, Any] | None = None, timeout: float | None = None):
        _ = timeout
        self.get_calls.append((url, params))
        return _Response(self.payload)

    async def post(self, *_args: Any, **_kwargs: Any):
        self.post_called = True
        raise AssertionError("OrderBookSource must use REST GET, not JSON-RPC POST")


class _DeribitClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.get_calls: list[tuple[str, dict[str, Any] | None]] = []

    async def get(self, url: str, *, params: dict[str, Any] | None = None, timeout: float | None = None):
        _ = timeout
        self.get_calls.append((url, params))
        return _Response(self.payload)


def test_orderbook_source_fetches_rest_book_endpoint() -> None:
    payload = {
        "bids": [{"price": "0.55", "size": "1000"}],
        "asks": [{"price": "0.56", "size": "200"}],
    }
    client = _OrderBookClient(payload)
    source = OrderBookSource("https://clob.polymarket.com")

    result = asyncio.run(source.fetch_book(client, "token-123"))

    assert result == payload
    assert client.post_called is False
    assert client.get_calls == [
        ("https://clob.polymarket.com/book", {"token_id": "token-123"}),
    ]


def test_deribit_source_parses_instrument_name_option_type_and_expiry() -> None:
    expiry = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%d%b%y").upper()
    far_expiry = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%d%b%y").upper()
    payload = {
        "result": [
            {"instrument_name": f"BTC-{expiry}-90000-C", "open_interest": 100.0},
            {"instrument_name": f"BTC-{expiry}-80000-P", "open_interest": 250.0},
            {"instrument_name": f"BTC-{far_expiry}-70000-P", "open_interest": 999.0},
        ]
    }
    client = _DeribitClient(payload)
    source = DeribitSource()

    pcr, oi = asyncio.run(source.fetch_pcr(client, max_days_to_expiry=10))

    assert pcr == 2.5
    assert oi == 350.0
    assert client.get_calls[0][1] == {"currency": "BTC", "kind": "option"}


def test_deribit_empty_result_returns_none_pcr() -> None:
    client = _DeribitClient({"result": []})
    source = DeribitSource()
    pcr, oi = asyncio.run(source.fetch_pcr(client))
    assert pcr is None
    assert oi == 0.0


def test_deribit_source_caches_within_window() -> None:
    expiry = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%d%b%y").upper()
    payload = {
        "result": [
            {"instrument_name": f"BTC-{expiry}-90000-C", "open_interest": 50.0},
            {"instrument_name": f"BTC-{expiry}-80000-P", "open_interest": 50.0},
        ]
    }
    client = _DeribitClient(payload)
    source = DeribitSource()
    asyncio.run(source.fetch_pcr(client, cache_seconds=300.0))
    asyncio.run(source.fetch_pcr(client, cache_seconds=300.0))
    assert len(client.get_calls) == 1


def test_orderbook_source_no_token_returns_none_no_request() -> None:
    client = _OrderBookClient({})
    source = OrderBookSource("https://clob.polymarket.com")
    result = asyncio.run(source.fetch_book(client, None))
    assert result is None
    assert client.get_calls == []


def test_orderbook_source_caches_within_window() -> None:
    payload = {"bids": [], "asks": []}
    client = _OrderBookClient(payload)
    source = OrderBookSource("https://clob.polymarket.com")
    asyncio.run(source.fetch_book(client, "tok1", cache_seconds=60.0))
    asyncio.run(source.fetch_book(client, "tok1", cache_seconds=60.0))
    assert len(client.get_calls) == 1


def test_orderbook_source_non_dict_response_raises_invalid_payload() -> None:
    class _ListResponse:
        def raise_for_status(self) -> None:
            return None
        def json(self) -> Any:
            return [1, 2, 3]

    class _Client:
        async def get(self, url: str, *, params: Any = None, timeout: Any = None) -> Any:
            return _ListResponse()

    source = OrderBookSource("https://clob.polymarket.com")
    with pytest.raises(RuntimeError, match="invalid payload"):
        asyncio.run(source.fetch_book(_Client(), "tok1"))


def test_orderbook_source_raises_context_on_http_error() -> None:
    class _ErrorResponse:
        def raise_for_status(self) -> None:
            raise RuntimeError("404 not found")

        def json(self) -> Any:
            return {}

    class _Client:
        async def get(self, url: str, *, params: Any = None, timeout: Any = None) -> Any:
            return _ErrorResponse()

    source = OrderBookSource("https://clob.polymarket.com")
    with pytest.raises(RuntimeError, match="CLOB /book failed for token_id=tok1"):
        asyncio.run(source.fetch_book(_Client(), "tok1"))


# ---------------------------------------------------------------------------
# FearGreed source
# ---------------------------------------------------------------------------


class _FearGreedClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.get_calls: list[tuple[str, dict[str, Any] | None]] = []

    async def get(self, url: str, *, params: dict[str, Any] | None = None, timeout: float | None = None):
        _ = timeout
        self.get_calls.append((url, params))
        return _Response(self.payload)


def test_fear_greed_returns_parsed_value() -> None:
    payload = {"data": [{"value": "22"}]}
    client = _FearGreedClient(payload)
    source = FearGreedSource()
    result = asyncio.run(source.fetch_index(client))
    assert result == 22.0


def test_fear_greed_extreme_greed() -> None:
    payload = {"data": [{"value": "82"}]}
    client = _FearGreedClient(payload)
    source = FearGreedSource()
    result = asyncio.run(source.fetch_index(client))
    assert result == 82.0


def test_fear_greed_caches_within_window() -> None:
    payload = {"data": [{"value": "30"}]}
    client = _FearGreedClient(payload)
    source = FearGreedSource()
    asyncio.run(source.fetch_index(client, cache_seconds=300.0))
    asyncio.run(source.fetch_index(client, cache_seconds=300.0))
    assert len(client.get_calls) == 1


def test_fear_greed_empty_data_returns_stale_cache() -> None:
    payload = {"data": [{"value": "45"}]}
    client = _FearGreedClient(payload)
    source = FearGreedSource()
    first = asyncio.run(source.fetch_index(client, cache_seconds=0.0))
    # Return empty response → should return cached value from first call
    client.payload = {"data": []}
    second = asyncio.run(source.fetch_index(client, cache_seconds=0.0))
    assert second == first


def test_fear_greed_request_uses_limit_1_param() -> None:
    payload = {"data": [{"value": "50"}]}
    client = _FearGreedClient(payload)
    source = FearGreedSource()
    asyncio.run(source.fetch_index(client, cache_seconds=0.0))
    assert client.get_calls[0][1] == {"limit": "1"}
