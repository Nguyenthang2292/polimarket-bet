from __future__ import annotations

import os
from typing import Any

import pytest

# Ensure settings-backed panel package imports do not fail during test collection.
os.environ.setdefault("POLYMARKET_PRIVATE_KEY", "0xdeadbeef")
os.environ.setdefault("POLYMARKET_FUNDER_ADDRESS", "0xfunder")
os.environ.setdefault("POLYMARKET_API_KEY", "test-api-key")
os.environ.setdefault("POLYMARKET_API_SECRET", "test-secret")
os.environ.setdefault("POLYMARKET_API_PASSPHRASE", "test-pass")
os.environ.setdefault("GROK_API_KEY", "test-grok-key")

import src.iching.filter as filter_module
from src.gui.panels.iching import _MatchAwareRAGChain


def _chain_with_context(match_context: str) -> _MatchAwareRAGChain:
    chain = object.__new__(_MatchAwareRAGChain)
    chain._match_context = match_context
    return chain


def test_build_prompt_without_match_context_keeps_base_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        filter_module._NonStreamingRAGChain,
        "_build_prompt",
        lambda self, hexagram, topic_docs, step, prior_context: "BASE PROMPT",
    )
    chain = _chain_with_context("")

    prompt = chain._build_prompt(None, "", None, "")  # type: ignore[arg-type]

    assert prompt == "BASE PROMPT"


def test_build_prompt_with_match_context_prepends_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        filter_module._NonStreamingRAGChain,
        "_build_prompt",
        lambda self, hexagram, topic_docs, step, prior_context: "BASE PROMPT",
    )
    chain = _chain_with_context("Tran: A vs B. Doi phan tich: A.")

    prompt = chain._build_prompt(None, "", None, "")  # type: ignore[arg-type]

    assert prompt.startswith("=== NGỮ CẢNH TRẬN ĐẤU ===")
    assert "Tran: A vs B. Doi phan tich: A." in prompt
    assert prompt.endswith("BASE PROMPT")


@pytest.mark.asyncio
async def test_synthesize_with_match_context_prepends_context(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def _fake_synthesize(self, hexagram: Any, accumulated_context: str) -> str:
        captured["value"] = accumulated_context
        return "SYNTH"

    monkeypatch.setattr(filter_module._NonStreamingRAGChain, "_synthesize", _fake_synthesize)
    chain = _chain_with_context("Tran: X vs Y. Doi phan tich: X.")

    output = await chain._synthesize(None, "ctx body")  # type: ignore[arg-type]

    assert output == "SYNTH"
    assert str(captured["value"]).startswith("=== NGỮ CẢNH TRẬN ĐẤU ===")
    assert "ctx body" in str(captured["value"])


@pytest.mark.asyncio
async def test_synthesize_without_match_context_keeps_original(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def _fake_synthesize(self, hexagram: Any, accumulated_context: str) -> str:
        captured["value"] = accumulated_context
        return "SYNTH"

    monkeypatch.setattr(filter_module._NonStreamingRAGChain, "_synthesize", _fake_synthesize)
    chain = _chain_with_context("")

    output = await chain._synthesize(None, "ctx original")  # type: ignore[arg-type]

    assert output == "SYNTH"
    assert captured["value"] == "ctx original"
