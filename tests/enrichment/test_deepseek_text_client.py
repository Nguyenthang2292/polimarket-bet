from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.enrichment.deepseek_text_client import DeepSeekTextClient


class _FakeCompletions:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
        )


class _FakeClient:
    def __init__(self) -> None:
        self.completions = _FakeCompletions()
        self.chat = SimpleNamespace(completions=self.completions)


@pytest.mark.asyncio
async def test_complete_uses_flash_non_thinking() -> None:
    fake_client = _FakeClient()
    client = DeepSeekTextClient(api_key="k", client=fake_client)

    result = await client.complete("prompt")

    assert result == "ok"
    call = fake_client.completions.calls[0]
    assert call["model"] == "deepseek-v4-flash"
    assert call["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "reasoning_effort" not in call


@pytest.mark.asyncio
async def test_complete_with_search_uses_pro_thinking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_SEARCH_REASONING_EFFORT", "max")
    fake_client = _FakeClient()
    client = DeepSeekTextClient(api_key="k", client=fake_client)

    result = await client.complete_with_search("prompt")

    assert result == "ok"
    call = fake_client.completions.calls[0]
    assert call["model"] == "deepseek-v4-pro"
    assert call["extra_body"] == {"thinking": {"type": "enabled"}}
    assert call["reasoning_effort"] == "max"
