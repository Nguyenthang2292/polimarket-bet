from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from src.btc_auto.market_signal_sources import DeribitSource, OrderBookSource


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

