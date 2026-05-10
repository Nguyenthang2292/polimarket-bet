from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.hermes_orchestrator.gemini_reasoner import GeminiReasoner


class _AsyncPager:
    def __init__(self, items: list[Any]) -> None:
        self._items = iter(items)

    def __aiter__(self) -> "_AsyncPager":
        return self

    async def __anext__(self) -> Any:
        try:
            return next(self._items)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class _FakeModels:
    def __init__(self, models: list[Any], *, fail_first_model: str | None = None) -> None:
        self._models = models
        self._fail_first_model = fail_first_model
        self.generate_calls: list[str] = []

    async def list(self) -> _AsyncPager:
        return _AsyncPager(self._models)

    async def generate_content(self, **kwargs: Any) -> SimpleNamespace:
        model = str(kwargs["model"])
        self.generate_calls.append(model)
        if self._fail_first_model == model:
            raise RuntimeError("404 NOT_FOUND: model is not available")
        return SimpleNamespace(text="{}")


class _FakeClient:
    def __init__(self, models: _FakeModels) -> None:
        self.aio = SimpleNamespace(models=models)


def _model(name: str, methods: list[str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        name=f"models/{name}",
        supported_generation_methods=methods or ["generateContent"],
    )


@pytest.mark.asyncio
async def test_gemini_reasoner_auto_selects_latest_text_model() -> None:
    fake_models = _FakeModels(
        [
            _model("gemini-3.1-flash-live-preview"),
            _model("gemini-3-flash-preview"),
            _model("gemini-3.1-pro-preview"),
            _model("gemini-2.5-pro"),
            _model("gemini-3.1-flash-preview-tts"),
        ]
    )
    reasoner = GeminiReasoner("test-key", client=_FakeClient(fake_models))

    assert await reasoner._resolve_model_name() == "gemini-3.1-pro-preview"


@pytest.mark.asyncio
async def test_gemini_reasoner_auto_falls_back_when_latest_unavailable() -> None:
    fake_models = _FakeModels(
        [_model("gemini-3.1-pro-preview"), _model("gemini-3-flash-preview")],
        fail_first_model="gemini-3.1-pro-preview",
    )
    reasoner = GeminiReasoner("test-key", client=_FakeClient(fake_models))
    model = await reasoner._resolve_model_name()

    await reasoner._generate_content(prompt="x", system_prompt="y", model=model)

    assert fake_models.generate_calls == ["gemini-3.1-pro-preview", "gemini-3-pro-preview"]
