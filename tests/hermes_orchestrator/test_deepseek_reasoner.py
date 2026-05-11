from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.hermes_orchestrator.deepseek_reasoner import DeepSeekReasoner


class _FakeCompletions:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[str] = []

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(str(kwargs["model"]))
        if self.fail:
            raise RuntimeError("deepseek down")
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))],
        )


class _FakeClient:
    def __init__(self, *, fail: bool = False) -> None:
        completions = _FakeCompletions(fail=fail)
        self.completions = completions
        self.chat = SimpleNamespace(completions=completions)


class _FallbackReasoner:
    def __init__(self) -> None:
        self.calls = 0

    async def propose_patch(self, *_args: Any) -> dict[str, Any]:
        self.calls += 1
        return {"fast_scan_enabled": False}


@pytest.mark.asyncio
async def test_deepseek_reasoner_uses_deepseek_v4_pro() -> None:
    fake_client = _FakeClient()
    reasoner = DeepSeekReasoner(api_key="", client=fake_client, target="live_trading")

    response = await reasoner._generate_content(prompt="x", system_prompt="y", model="deepseek-v4-pro")

    assert response.text == "{}"
    assert fake_client.completions.calls == ["deepseek-v4-pro"]


@pytest.mark.asyncio
async def test_deepseek_reasoner_falls_back_to_gemini_reasoner() -> None:
    fallback = _FallbackReasoner()
    reasoner = DeepSeekReasoner(
        api_key="",
        client=_FakeClient(fail=True),
        fallback_reasoner=fallback,  # type: ignore[arg-type]
        target="live_trading",
    )

    patch = await reasoner.propose_patch(object(), object(), {})

    assert patch == {"fast_scan_enabled": False}
    assert fallback.calls == 1
