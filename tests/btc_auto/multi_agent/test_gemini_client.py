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
    assert calls.count("function") == len(client._model_candidates)
    assert calls[-1] == "grounding"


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
    assert calls.count("function") == len(client._model_candidates)
    assert calls.count("grounding") == len(client._model_candidates)
    assert calls[-1] == "serp"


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
async def test_plain_path_falls_back_across_models_until_one_succeeds() -> None:
    events: list[tuple[str, str]] = []
    attempts: list[str] = []

    async def _event_hook(event_type: str, detail: str) -> None:
        events.append((event_type, detail))

    client = GeminiAgentClient(
        KeyPool(["k1"]),
        model="gemini-3.1-pro-preview-customtools",
        fallback_models=[
            "gemini-3.1-pro-preview",
            "gemini-2.5-pro",
        ],
        event_hook=_event_hook,
    )

    async def _plain(_system: str, _user: str) -> str:
        model_name = client._resolve_model_name()
        attempts.append(model_name)
        if model_name != "gemini-2.5-pro":
            raise RuntimeError(f"{model_name} unavailable")
        return "backup-ok"

    client._chat_plain = _plain  # type: ignore[method-assign]

    result = await client.chat("sys", "user", enable_search=False)

    assert result == "backup-ok"
    assert attempts == [
        "gemini-3.1-pro-preview-customtools",
        "gemini-3.1-pro-preview",
        "gemini-2.5-pro",
    ]
    assert any(event == "gemini_model_fallback" for event, _detail in events)


@pytest.mark.asyncio
async def test_function_calling_exhausts_models_then_grounding_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    client = GeminiAgentClient(
        KeyPool(["k1"]),
        model="gemini-3.1-pro-preview-customtools",
        fallback_models=["gemini-3.1-pro-preview"],
    )
    function_models: list[str] = []
    grounding_models: list[str] = []

    async def _fail_function(_system: str, _user: str) -> str:
        function_models.append(client._resolve_model_name())
        raise RuntimeError("function path unavailable")

    async def _grounding(_system: str, _user: str) -> str:
        grounding_models.append(client._resolve_model_name())
        return "grounding-ok"

    monkeypatch.setattr(client, "_chat_with_function_calling", _fail_function)
    monkeypatch.setattr(client, "_chat_with_grounding", _grounding)

    result = await client.chat("sys", "user", enable_search=True)

    assert result == "grounding-ok"
    assert function_models == [
        "gemini-3.1-pro-preview-customtools",
        "gemini-3.1-pro-preview",
    ]
    assert grounding_models == ["gemini-3.1-pro-preview-customtools"]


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
