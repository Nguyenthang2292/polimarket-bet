from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.gemini_client import GeminiAgentClient
from src.enrichment.provider_mesh.key_pool import KeyPool


@pytest.mark.asyncio
async def test_key_rotation_round_robin_order() -> None:
    client = GeminiAgentClient(KeyPool(["k1", "k2", "k3"]))
    assert client._next_key() == "k1"
    assert client._next_key() == "k2"
    assert client._next_key() == "k3"
    assert client._next_key() == "k1"


@pytest.mark.asyncio
async def test_function_calling_failure_falls_back_to_grounding(monkeypatch: pytest.MonkeyPatch) -> None:
    client = GeminiAgentClient(KeyPool(["k1"]))
    calls: list[str] = []

    async def _fail(*_args, **_kwargs) -> str:
        calls.append("function")
        raise RuntimeError("boom")

    async def _ground(*_args, **_kwargs) -> str:
        calls.append("grounding")
        return "grounding-ok"

    monkeypatch.setattr(client, "_chat_with_function_calling", _fail)
    monkeypatch.setattr(client, "_chat_with_grounding", _ground)
    result = await client.chat("sys", "user", enable_search=True)
    assert result == "grounding-ok"
    assert calls == ["function", "grounding"]


@pytest.mark.asyncio
async def test_grounding_failure_falls_back_to_serp(monkeypatch: pytest.MonkeyPatch) -> None:
    client = GeminiAgentClient(KeyPool(["k1"]))
    calls: list[str] = []

    async def _fail(*_args, **_kwargs) -> str:
        calls.append("function")
        raise RuntimeError("f")

    async def _fail_ground(*_args, **_kwargs) -> str:
        calls.append("grounding")
        raise RuntimeError("g")

    async def _serp(*_args, **_kwargs) -> str:
        calls.append("serp")
        return "serp-ok"

    monkeypatch.setattr(client, "_chat_with_function_calling", _fail)
    monkeypatch.setattr(client, "_chat_with_grounding", _fail_ground)
    monkeypatch.setattr(client, "_chat_with_serp_fallback", _serp)
    result = await client.chat("sys", "user", enable_search=True)
    assert result == "serp-ok"
    assert calls == ["function", "grounding", "serp"]


@pytest.mark.asyncio
async def test_enable_search_false_only_plain_path(monkeypatch: pytest.MonkeyPatch) -> None:
    client = GeminiAgentClient(KeyPool(["k1"]))
    calls: list[str] = []

    async def _plain(*_args, **_kwargs) -> str:
        calls.append("plain")
        return "plain-ok"

    async def _unexpected(*_args, **_kwargs) -> str:
        raise AssertionError("search paths must not be called")

    monkeypatch.setattr(client, "_chat_plain", _plain)
    monkeypatch.setattr(client, "_chat_with_function_calling", _unexpected)
    monkeypatch.setattr(client, "_chat_with_grounding", _unexpected)
    monkeypatch.setattr(client, "_chat_with_serp_fallback", _unexpected)
    result = await client.chat("sys", "user", enable_search=False)
    assert result == "plain-ok"
    assert calls == ["plain"]


@pytest.mark.asyncio
async def test_serp_fallback_without_serp_client_still_returns_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = GeminiAgentClient(KeyPool(["k1"]), serp_client=None)

    async def _plain(_system: str, user: str) -> str:
        return f"plain::{user}"

    monkeypatch.setattr(client, "_chat_plain", _plain)
    result = await client._chat_with_serp_fallback("sys", "hello")
    assert result.startswith("plain::")
