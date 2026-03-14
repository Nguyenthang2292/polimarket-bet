from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest
import respx

from src.enrichment.exceptions import (
    GrokModelNotFoundError,
    GrokRateLimitError,
    GrokServerError,
    GrokTimeoutError,
)
from src.enrichment.grok_client import GrokClient

XAI_BASE = "https://api.x.ai"


def make_client(**kwargs) -> GrokClient:
    return GrokClient(api_key="test-key", base_url=XAI_BASE, **kwargs)


@respx.mock
@pytest.mark.asyncio
async def test_get_model_list_sorts_desc_and_caches() -> None:
    route = respx.get(f"{XAI_BASE}/v1/models").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"id": "grok-older", "created": 100},
                    {"id": "grok-newer", "created": 300},
                    {"id": "grok-mid", "created": 200},
                ],
            },
        ),
    )

    client = make_client()
    first = await client.get_model_list()
    second = await client.get_model_list()

    assert first == ["grok-newer", "grok-mid", "grok-older"]
    assert second == first
    assert route.call_count == 1


@respx.mock
@pytest.mark.asyncio
async def test_get_latest_model_returns_first_sorted_model() -> None:
    respx.get(f"{XAI_BASE}/v1/models").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "grok-latest", "created": 200}]},
        ),
    )

    client = make_client()
    latest = await client.get_latest_model()

    assert latest == "grok-latest"


@respx.mock
@pytest.mark.asyncio
async def test_chat_complete_sends_search_params_and_returns_content() -> None:
    route = respx.post(f"{XAI_BASE}/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "analysis text",
                        },
                    },
                ],
            },
        ),
    )

    client = make_client()
    content = await client.chat_complete(
        model="grok-4",
        messages=[{"role": "user", "content": "hello"}],
        search_parameters={"mode": "on"},
    )

    assert content == "analysis text"
    request = route.calls[0].request
    assert request.headers["Authorization"] == "Bearer test-key"
    payload = request.content.decode("utf-8")
    assert "\"search_parameters\":{\"mode\":\"on\"}" in payload


@respx.mock
@pytest.mark.asyncio
async def test_chat_complete_retries_on_5xx_then_raises() -> None:
    respx.post(f"{XAI_BASE}/v1/chat/completions").mock(
        return_value=httpx.Response(503, text="service unavailable"),
    )

    client = make_client(max_retries=1)
    with pytest.raises(GrokServerError):
        await client.chat_complete(
            model="grok-4",
            messages=[{"role": "user", "content": "hello"}],
        )


@respx.mock
@pytest.mark.asyncio
async def test_chat_complete_raises_rate_limit_without_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    sleep_mock = AsyncMock()
    monkeypatch.setattr("src.enrichment.grok_client.asyncio.sleep", sleep_mock)

    respx.post(f"{XAI_BASE}/v1/chat/completions").mock(
        return_value=httpx.Response(429, text="rate limit"),
    )

    client = make_client(max_retries=3)
    with pytest.raises(GrokRateLimitError):
        await client.chat_complete(
            model="grok-4",
            messages=[{"role": "user", "content": "hello"}],
        )

    sleep_mock.assert_not_called()


@respx.mock
@pytest.mark.asyncio
async def test_chat_complete_raises_timeout_after_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    sleep_mock = AsyncMock()
    monkeypatch.setattr("src.enrichment.grok_client.asyncio.sleep", sleep_mock)

    respx.post(f"{XAI_BASE}/v1/chat/completions").mock(
        side_effect=httpx.TimeoutException("timeout"),
    )

    client = make_client(max_retries=2)
    with pytest.raises(GrokTimeoutError):
        await client.chat_complete(
            model="grok-4",
            messages=[{"role": "user", "content": "hello"}],
        )

    assert sleep_mock.await_count == 2


@respx.mock
@pytest.mark.asyncio
async def test_get_model_list_raises_when_empty() -> None:
    respx.get(f"{XAI_BASE}/v1/models").mock(
        return_value=httpx.Response(200, json={"data": []}),
    )

    client = make_client()
    with pytest.raises(GrokModelNotFoundError):
        await client.get_model_list()
