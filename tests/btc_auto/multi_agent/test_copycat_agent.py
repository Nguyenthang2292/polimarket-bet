from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.agents.copycat_agent import CopycatAgent
from src.btc_auto.multi_agent.models import AgentRuntimeConfig


class _FakeGemini:
    async def chat(self, *_args, **_kwargs) -> str:
        return '{"valid": false, "confidence_adjustment": -0.1, "reasoning": "late copy"}'


@pytest.mark.asyncio
async def test_copycat_agent_invalid_filter_verdict_skips_signal() -> None:
    agent = CopycatAgent(
        interval=1.0,
        config=AgentRuntimeConfig(gemini_filter=True, signal_ttl_seconds=300),
        gemini_client=_FakeGemini(),
        raw_signal_provider=lambda: {
            "market_id": "c1",
            "direction": "YES",
            "confidence": 0.67,
            "size": 12.0,
            "wallet": "0xabc",
        },
    )
    assert await agent.evaluate() is None
