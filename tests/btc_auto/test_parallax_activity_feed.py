from __future__ import annotations

from typing import Any

import pytest

from src.btc_auto.parallax_activity_feed import ParallaxActivityFeed


class _Response:
    def __init__(self, payload: Any) -> None:
        self.status_code = 200
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class _AsyncClient:
    calls: list[tuple[str, dict[str, Any]]] = []
    payloads: list[Any] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)

    async def __aenter__(self) -> "_AsyncClient":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _ = (exc_type, exc, tb)

    async def aclose(self) -> None:
        return None

    async def get(self, url: str, *, params: dict[str, Any]) -> _Response:
        self.calls.append((url, params))
        payload = self.payloads[min(len(self.calls) - 1, len(self.payloads) - 1)]
        return _Response(payload)


@pytest.mark.asyncio
async def test_feed_warms_up_then_emits_new_buy_trades(monkeypatch: pytest.MonkeyPatch) -> None:
    warmup_event = {
        "proxyWallet": "0xabc",
        "asset": "token-a",
        "conditionId": "cond-a",
        "side": "BUY",
        "outcomeIndex": 0,
        "price": "0.41",
        "size": "2.0",
        "timestamp": "2026-05-08T12:00:00Z",
        "title": "BTC up?",
        "transactionHash": "0xhash-1",
        "slug": "btc-updown-5m-1",
    }
    emitted_event = dict(warmup_event)
    emitted_event["transactionHash"] = "0xhash-2"
    _AsyncClient.payloads = [[warmup_event], [emitted_event], [emitted_event]]
    _AsyncClient.calls = []
    monkeypatch.setattr("src.btc_auto.parallax_activity_feed.httpx.AsyncClient", _AsyncClient)

    feed = ParallaxActivityFeed(targets=("0xabc",), poll_ms=250)

    first = await feed.poll_once()
    second = await feed.poll_once()
    third = await feed.poll_once()

    assert first == []
    assert len(second) == 1
    assert second[0].outcome == "YES"
    assert second[0].amount_usdc == pytest.approx(0.82)
    assert third == []
