from __future__ import annotations

import pytest

from src.enrichment.rotating_gemini_client import RotatingGeminiClient


@pytest.mark.asyncio
async def test_complete_with_search_rotates_across_keys(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    class _FakeGeminiTextClient:
        def __init__(self, api_key: str, model: str = "auto") -> None:
            self.api_key = api_key
            self.model = model

        async def complete_with_search(self, prompt: str) -> str:
            calls.append((self.api_key, prompt))
            return f"{self.api_key}:{prompt}"

    monkeypatch.setattr(
        "src.enrichment.gemini_text_client.GeminiTextClient",
        _FakeGeminiTextClient,
    )

    client = RotatingGeminiClient.from_key_string("key-1,key-2,key-3", model="auto")

    first = await client.complete_with_search("first")
    second = await client.complete_with_search("second")
    third = await client.complete_with_search("third")
    fourth = await client.complete_with_search("fourth")

    assert first == "key-1:first"
    assert second == "key-2:second"
    assert third == "key-3:third"
    assert fourth == "key-1:fourth"
    assert calls == [
        ("key-1", "first"),
        ("key-2", "second"),
        ("key-3", "third"),
        ("key-1", "fourth"),
    ]
