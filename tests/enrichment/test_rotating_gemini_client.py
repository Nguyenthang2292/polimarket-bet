from __future__ import annotations

import asyncio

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


@pytest.mark.asyncio
async def test_complete_with_search_does_not_hedge_by_default(monkeypatch) -> None:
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
    monkeypatch.setattr(
        "src.enrichment.rotating_gemini_client._SEARCH_HEDGE_DELAY_SECONDS",
        0.01,
    )

    client = RotatingGeminiClient.from_key_string("key-1,key-2", model="auto")

    result = await client.complete_with_search("prompt")

    assert result == "key-1:prompt"
    assert calls == [("key-1", "prompt")]


@pytest.mark.asyncio
async def test_preflight_checks_all_keys(monkeypatch) -> None:
    calls: list[str] = []

    class _FakeGeminiTextClient:
        def __init__(self, api_key: str, model: str = "auto") -> None:
            self.api_key = api_key
            self.model = model

        async def preflight(self) -> None:
            calls.append(self.api_key)

        async def complete(self, prompt: str) -> str:
            return f"{self.api_key}:{prompt}"

        async def complete_with_search(self, prompt: str) -> str:
            return f"{self.api_key}:{prompt}"

    monkeypatch.setattr(
        "src.enrichment.gemini_text_client.GeminiTextClient",
        _FakeGeminiTextClient,
    )

    client = RotatingGeminiClient.from_key_string("key-1,key-2,key-3", model="auto")

    await client.preflight()

    assert sorted(calls) == ["key-1", "key-2", "key-3"]


@pytest.mark.asyncio
async def test_complete_with_search_hedges_to_next_key_when_primary_is_slow(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_SEARCH_HEDGE_ENABLED", "true")
    calls: list[tuple[str, str]] = []

    class _FakeGeminiTextClient:
        def __init__(self, api_key: str, model: str = "auto") -> None:
            self.api_key = api_key
            self.model = model

        async def complete_with_search(self, prompt: str) -> str:
            calls.append((self.api_key, prompt))
            if self.api_key == "key-1":
                await asyncio.sleep(0.05)
                return "too-late"
            await asyncio.sleep(0.01)
            return f"{self.api_key}:{prompt}"

    monkeypatch.setattr(
        "src.enrichment.gemini_text_client.GeminiTextClient",
        _FakeGeminiTextClient,
    )
    monkeypatch.setattr(
        "src.enrichment.rotating_gemini_client._SEARCH_HEDGE_DELAY_SECONDS",
        0.01,
    )

    client = RotatingGeminiClient.from_key_string("key-1,key-2,key-3", model="auto")

    result = await client.complete_with_search("prompt")

    assert result == "key-2:prompt"
    assert calls == [("key-1", "prompt"), ("key-2", "prompt")]


@pytest.mark.asyncio
async def test_complete_with_search_falls_through_to_next_key_after_error(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_SEARCH_HEDGE_ENABLED", "true")
    calls: list[tuple[str, str]] = []

    class _FakeGeminiTextClient:
        def __init__(self, api_key: str, model: str = "auto") -> None:
            self.api_key = api_key
            self.model = model

        async def complete_with_search(self, prompt: str) -> str:
            calls.append((self.api_key, prompt))
            if self.api_key == "key-1":
                raise RuntimeError("primary failed")
            return f"{self.api_key}:{prompt}"

    monkeypatch.setattr(
        "src.enrichment.gemini_text_client.GeminiTextClient",
        _FakeGeminiTextClient,
    )
    monkeypatch.setattr(
        "src.enrichment.rotating_gemini_client._SEARCH_HEDGE_DELAY_SECONDS",
        0.01,
    )

    client = RotatingGeminiClient.from_key_string("key-1,key-2,key-3", model="auto")

    result = await client.complete_with_search("prompt")

    assert result == "key-2:prompt"
    assert calls == [("key-1", "prompt"), ("key-2", "prompt")]
