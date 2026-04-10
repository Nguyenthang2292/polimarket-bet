from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.enrichment.grok_llm_adapter import GrokLLMAdapter


@pytest.mark.asyncio
async def test_complete_resolves_model_once_then_cache() -> None:
    client = AsyncMock()
    client.get_latest_model = AsyncMock(return_value="grok-latest")
    client.chat_complete = AsyncMock(side_effect=["resp-1", "resp-2"])

    adapter = GrokLLMAdapter(client)
    first = await adapter.complete("prompt 1")
    second = await adapter.complete("prompt 2")

    assert first == "resp-1"
    assert second == "resp-2"
    client.get_latest_model.assert_awaited_once()
    assert client.chat_complete.await_count == 2


@pytest.mark.asyncio
async def test_complete_forwards_prompt_to_chat_complete() -> None:
    client = AsyncMock()
    client.get_latest_model = AsyncMock(return_value="grok-latest")
    client.chat_complete = AsyncMock(return_value="done")

    adapter = GrokLLMAdapter(client)
    _ = await adapter.complete("hello from adapter")

    client.chat_complete.assert_awaited_once_with(
        model="grok-latest",
        messages=[{"role": "user", "content": "hello from adapter"}],
    )
