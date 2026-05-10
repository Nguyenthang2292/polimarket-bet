from __future__ import annotations

from typing import Any

import pytest

from src.hermes_orchestrator.data_collector import DataCollector


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeAsyncClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = args, kwargs

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        _ = args

    async def get(self, url: str) -> _FakeResponse:
        if "alternative.me" in url:
            return _FakeResponse({"data": [{"value": "50", "value_classification": "Neutral"}]})
        return _FakeResponse({"bitcoin": {"usd": 100000.0}})


@pytest.mark.asyncio
async def test_market_context_tolerates_missing_coingecko_change(monkeypatch) -> None:
    monkeypatch.setattr("src.hermes_orchestrator.data_collector.httpx.AsyncClient", _FakeAsyncClient)

    ctx = await DataCollector(dynamo_reader=object())._collect_market_context()

    assert ctx.btc_price_usd == 100000.0
    assert ctx.btc_24h_change_pct == 0.0
