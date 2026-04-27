from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.multi_agent.agents.whale_agent import WhaleAgent
from src.multi_agent.gemini_client import GeminiAgentClient
from src.multi_agent.models import AgentRuntimeConfig


def _config() -> AgentRuntimeConfig:
    return AgentRuntimeConfig(
        enabled=True,
        evaluate_cache_window_seconds=60,
        evaluate_pull_timeout_seconds=3.0,
    )


def _gemini(response: str) -> GeminiAgentClient:
    client = MagicMock(spec=GeminiAgentClient)
    client.chat = AsyncMock(return_value=response)
    return client


def _yes_signal_json(confidence: float = 0.8) -> str:
    return json.dumps({
        "direction": "YES",
        "confidence": confidence,
        "size_usd": 50.0,
        "whale_count": 3,
        "reasoning": "whales are buying",
    })


class _ProviderWithSnapshot:
    def __init__(self, snapshot: dict[str, Any] | None) -> None:
        self._snapshot = snapshot

    async def get_market_snapshot(
        self,
        market_id: str,
        *,
        cache_window_seconds: int,
        pull_timeout_seconds: float,
    ) -> dict[str, Any] | None:
        return self._snapshot


class _ProviderWithoutSnapshot:
    """Callable provider that does NOT expose get_market_snapshot."""

    async def __call__(self) -> list[dict[str, Any]]:
        return []


# ---------------------------------------------------------------------------
# Whale abstain path: snapshot available but returns None
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evaluate_market_abstains_when_snapshot_is_none() -> None:
    """When get_market_snapshot returns None, agent must return None — not do a full scan."""
    gemini = _gemini(_yes_signal_json())
    provider = _ProviderWithSnapshot(snapshot=None)
    agent = WhaleAgent(
        interval=60.0,
        config=_config(),
        gemini_client=gemini,
        whale_data_provider=provider,
    )

    result = await agent.evaluate_market("market-123", context={})

    assert result is None
    gemini.chat.assert_not_called()


@pytest.mark.asyncio
async def test_evaluate_market_uses_snapshot_dict_when_available() -> None:
    """When get_market_snapshot returns a valid dict, evaluate_row should be called."""
    gemini = _gemini(_yes_signal_json())
    snapshot = {
        "market_id": "market-abc",
        "question": "Will X happen?",
        "yes_price": 0.65,
        "whale_count": 4,
    }
    provider = _ProviderWithSnapshot(snapshot=snapshot)
    agent = WhaleAgent(
        interval=60.0,
        config=_config(),
        gemini_client=gemini,
        whale_data_provider=provider,
    )

    result = await agent.evaluate_market("market-abc", context={})

    assert result is not None
    assert result.market_id == "market-abc"
    gemini.chat.assert_called_once()


@pytest.mark.asyncio
async def test_evaluate_market_falls_back_to_rows_map_when_no_snapshot_method() -> None:
    """If provider has no get_market_snapshot, fall back to _load_rows_map."""
    gemini = _gemini(_yes_signal_json())
    provider = _ProviderWithoutSnapshot()
    # Manually inject a row into the cache to avoid real fetch
    agent = WhaleAgent(
        interval=60.0,
        config=_config(),
        gemini_client=gemini,
        whale_data_provider=provider,
    )
    from datetime import datetime, timedelta, timezone

    agent._row_cache = {
        "market-xyz": {
            "market_id": "market-xyz",
            "question": "fallback question",
            "whale_count": 2,
            "yes_price": 0.5,
        }
    }
    agent._row_cache_expires_at = datetime.now(timezone.utc) + timedelta(seconds=60)

    result = await agent.evaluate_market("market-xyz", context={})

    assert result is not None
    assert result.market_id == "market-xyz"


@pytest.mark.asyncio
async def test_evaluate_market_returns_none_when_no_gemini() -> None:
    provider = _ProviderWithSnapshot(snapshot={"market_id": "m", "question": "Q", "yes_price": 0.5, "whale_count": 1})
    agent = WhaleAgent(
        interval=60.0,
        config=_config(),
        gemini_client=None,
        whale_data_provider=provider,
    )

    result = await agent.evaluate_market("m", context={})
    assert result is None


@pytest.mark.asyncio
async def test_evaluate_market_returns_none_for_empty_market_id() -> None:
    gemini = _gemini(_yes_signal_json())
    provider = _ProviderWithSnapshot(snapshot={"market_id": "m", "question": "Q", "yes_price": 0.5, "whale_count": 1})
    agent = WhaleAgent(
        interval=60.0,
        config=_config(),
        gemini_client=gemini,
        whale_data_provider=provider,
    )

    result = await agent.evaluate_market("   ", context={})
    assert result is None
