from __future__ import annotations

import pytest

from src.enrichment.rotating_deepseek_client import RotatingDeepSeekClient


@pytest.mark.asyncio
async def test_rotating_deepseek_client_round_robins(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class _FakeDeepSeekTextClient:
        def __init__(self, api_key: str, **_kwargs: object) -> None:
            self.api_key = api_key
            self.last_metadata = None

        async def preflight(self) -> None:
            return None

        async def complete(self, _prompt: str) -> str:
            calls.append(self.api_key)
            return self.api_key

        async def complete_with_search(self, _prompt: str) -> str:
            calls.append(self.api_key)
            return self.api_key

    monkeypatch.setattr(
        "src.enrichment.deepseek_text_client.DeepSeekTextClient",
        _FakeDeepSeekTextClient,
    )

    client = RotatingDeepSeekClient.from_key_string("key-1,key-2,key-3")

    assert await client.complete("x") == "key-1"
    assert await client.complete("x") == "key-2"
    assert await client.complete("x") == "key-3"
    assert await client.complete("x") == "key-1"
    assert calls == ["key-1", "key-2", "key-3", "key-1"]
