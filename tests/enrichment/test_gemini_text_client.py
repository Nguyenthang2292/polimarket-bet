from __future__ import annotations

import asyncio
from dataclasses import dataclass
import sys
import types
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


class _AsyncModelIterator:
    def __init__(self, models: list[_ModelSpec]) -> None:
        self._models = models
        self._index = 0

    def __aiter__(self) -> _AsyncModelIterator:
        return self

    async def __anext__(self) -> _ModelSpec:
        if self._index >= len(self._models):
            raise StopAsyncIteration
        item = self._models[self._index]
        self._index += 1
        return item


class _FakeAioModels:
    def __init__(self, response: _Response, available_models: list[_ModelSpec] | None = None) -> None:
        self.response = response
        self.called_with: dict[str, object] = {}
        self.available_models = available_models or []

    async def generate_content(
        self, *, model: str, contents: str, config: object | None = None
    ) -> _Response:
        self.called_with = {"model": model, "contents": contents}
        if config is not None:
            self.called_with["config"] = config
        return self.response

    async def list(self) -> _AsyncModelIterator:
        return _AsyncModelIterator(self.available_models)

class _FakeAioClient:
    def __init__(self, models: _FakeAioModels) -> None:
        self.models = models


class _FakeClient:
    def __init__(self, response: _Response, available_models: list[_ModelSpec] | None = None) -> None:
        aio_models = _FakeAioModels(response=response, available_models=available_models)
        self.aio = _FakeAioClient(models=aio_models)
        self._aio_models = aio_models

    @property
    def models(self) -> _FakeAioModels:
        return self._aio_models


class _FakeAioModels404(_FakeAioModels):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._call_count = 0

    async def generate_content(
        self, *, model: str, contents: str, config: object | None = None
    ) -> _Response:
        self._call_count += 1
        if self._call_count == 1:
            raise RuntimeError("404 NOT_FOUND. models/gemini-3.0-flash is not found")
        self.called_with = {"model": model, "contents": contents}
        if config is not None:
            self.called_with["config"] = config
        return _Response(text="fallback response")


def test_build_client_sets_http_timeout() -> None:
    sentinel = object()
    fake_types_module = types.ModuleType("google.genai.types")
    fake_http_options_calls: dict[str, object] = {}

    class _FakeHttpOptions:
        def __init__(self, *, timeout: int) -> None:
            fake_http_options_calls["timeout"] = timeout
            self.timeout = timeout

    setattr(fake_types_module, "HttpOptions", _FakeHttpOptions)

    fake_genai_module = types.ModuleType("google.genai")
    setattr(fake_genai_module, "types", fake_types_module)
    setattr(fake_genai_module, "Client", MagicMock(return_value=sentinel))

    fake_google_module = types.ModuleType("google")
    setattr(fake_google_module, "genai", fake_genai_module)

    with patch.dict(
        sys.modules,
        {
            "google": fake_google_module,
            "google.genai": fake_genai_module,
            "google.genai.types": fake_types_module,
        },
        clear=False,
    ):
        client = GeminiTextClient._build_client("k")

    assert client is sentinel
    _, kwargs = fake_genai_module.Client.call_args
    assert kwargs["api_key"] == "k"
    assert kwargs["http_options"].timeout == 70_000
    assert fake_http_options_calls["timeout"] == 70_000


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
    aio_models = _FakeAioModels404(_Response(text="unreachable"))
    fake_client = MagicMock()
    fake_client.aio.models = aio_models
    client = GeminiTextClient(api_key="k", model="gemini-3.0-flash", client=fake_client)

    output = await client.complete("prompt")

    assert output == "fallback response"
    assert aio_models._call_count == 2
    assert aio_models.called_with["model"] == "gemini-2.5-flash"
    assert client.model == "gemini-2.5-flash"


@pytest.mark.asyncio
async def test_complete_can_be_cancelled_by_wait_for() -> None:
    async def slow_generate(**kwargs):
        await asyncio.sleep(10)
        return _Response(text="never")

    aio_models = _FakeAioModels(_Response(text="never"))
    aio_models.generate_content = slow_generate
    fake_client = MagicMock()
    fake_client.aio.models = aio_models
    client = GeminiTextClient(api_key="k", model="gemini-3-flash-preview", client=fake_client)

    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        await asyncio.wait_for(client.complete("prompt"), timeout=0.05)
