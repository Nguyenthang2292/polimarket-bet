from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest

from src.enrichment.gemini_text_client import GeminiTextClient


@dataclass
class _Part:
    text: str


@dataclass
class _Content:
    parts: list[_Part]


@dataclass
class _Candidate:
    content: _Content


@dataclass
class _Response:
    text: str | None = None
    candidates: list[_Candidate] | None = None


@dataclass
class _ModelSpec:
    name: str
    supported_generation_methods: list[str] | None = None


class _FakeModels:
    def __init__(self, response: _Response, available_models: list[_ModelSpec] | None = None):
        self.response = response
        self.called_with: dict[str, object] = {}
        self.available_models = available_models or []

    def generate_content(self, *, model: str, contents: str, config: object | None = None) -> _Response:
        self.called_with = {"model": model, "contents": contents}
        if config is not None:
            self.called_with["config"] = config
        return self.response

    def list(self) -> list[_ModelSpec]:
        return self.available_models


class _FakeClient:
    def __init__(self, response: _Response, available_models: list[_ModelSpec] | None = None):
        self.models = _FakeModels(response=response, available_models=available_models)


@pytest.mark.asyncio
async def test_complete_returns_response_text() -> None:
    fake_client = _FakeClient(_Response(text="  hello world  "))
    client = GeminiTextClient(api_key="k", model="gemini-3-flash-preview", client=fake_client)

    output = await client.complete("prompt")

    assert output == "hello world"
    assert fake_client.models.called_with == {
        "model": "gemini-3-flash-preview",
        "contents": "prompt",
    }


@pytest.mark.asyncio
async def test_complete_with_search_passes_google_search_config() -> None:
    fake_client = _FakeClient(_Response(text="grounded answer"))
    client = GeminiTextClient(api_key="k", model="gemini-3-flash-preview", client=fake_client)

    fake_config = MagicMock()
    with patch.object(GeminiTextClient, "_build_google_search_config", return_value=fake_config):
        output = await client.complete_with_search("prompt")

    assert output == "grounded answer"
    assert fake_client.models.called_with["model"] == "gemini-3-flash-preview"
    assert fake_client.models.called_with["contents"] == "prompt"
    assert fake_client.models.called_with["config"] is fake_config


@pytest.mark.asyncio
async def test_complete_auto_uses_latest_model_from_api() -> None:
    fake_client = _FakeClient(
        _Response(text="latest"),
        available_models=[
            _ModelSpec(name="models/gemini-3-flash-preview", supported_generation_methods=["generateContent"]),
            _ModelSpec(name="models/gemini-2.5-pro-exp-03-25", supported_generation_methods=["generateContent"]),
            _ModelSpec(name="models/gemini-embedding-001", supported_generation_methods=["embedContent"]),
        ],
    )
    client = GeminiTextClient(api_key="k", model="auto", client=fake_client)

    output = await client.complete("prompt")

    assert output == "latest"
    assert fake_client.models.called_with == {
        "model": "gemini-3-flash-preview",
        "contents": "prompt",
    }
    assert client.model == "gemini-3-flash-preview"


@pytest.mark.asyncio
async def test_complete_falls_back_to_candidate_parts() -> None:
    fake_response = _Response(
        text=None,
        candidates=[_Candidate(content=_Content(parts=[_Part(text="a"), _Part(text="b")]))],
    )
    client = GeminiTextClient(
        api_key="k",
        model="gemini-3-flash-preview",
        client=_FakeClient(fake_response),
    )

    output = await client.complete("prompt")

    assert output == "a\nb"


@pytest.mark.asyncio
async def test_complete_raises_when_no_text_found() -> None:
    client = GeminiTextClient(
        api_key="k",
        model="gemini-3-flash-preview",
        client=_FakeClient(_Response(text=None, candidates=[])),
    )
    with pytest.raises(ValueError, match="does not contain text"):
        await client.complete("prompt")


@pytest.mark.asyncio
async def test_complete_auto_falls_back_when_no_generation_model_found() -> None:
    fake_client = _FakeClient(
        _Response(text="unused"),
        available_models=[
            _ModelSpec(name="models/gemini-embedding-001", supported_generation_methods=["embedContent"]),
        ],
    )
    client = GeminiTextClient(api_key="k", model="latest", client=fake_client)

    output = await client.complete("prompt")
    assert output == "unused"
    assert fake_client.models.called_with["model"] == "gemini-2.5-flash"


@pytest.mark.asyncio
async def test_generate_content_retries_fallback_on_404() -> None:
    """Khi model được discover trả 404 NOT_FOUND, client tự động reset về
    fallback model và thử lại — không raise exception ra ngoài."""
    call_count = 0

    class _FakeModels404(_FakeModels):
        def generate_content(self, *, model: str, contents: str, config: object | None = None) -> _Response:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("404 NOT_FOUND. models/gemini-3.0-flash is not found for API version v1beta")
            self.called_with = {"model": model, "contents": contents}
            return _Response(text="fallback response")

    fake_client = MagicMock()
    fake_client.models = _FakeModels404(_Response(text="unreachable"))
    client = GeminiTextClient(api_key="k", model="gemini-3.0-flash", client=fake_client)

    output = await client.complete("prompt")

    assert output == "fallback response"
    assert call_count == 2
    assert fake_client.models.called_with["model"] == "gemini-2.5-flash"
    assert client.model == "gemini-2.5-flash"
