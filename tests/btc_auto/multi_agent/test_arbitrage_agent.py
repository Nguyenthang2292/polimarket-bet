from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.agents.arbitrage_agent import ArbitrageAgent
from src.btc_auto.multi_agent.models import AgentRuntimeConfig


class _FakeGemini:
    async def chat(self, *_args, **_kwargs) -> str:
        return (
            '{"valid": true, "urgency": "high", '
            '"confidence_adjustment": 0.15, "reasoning": "spread unlikely to close quickly"}'
        )


@pytest.mark.asyncio
async def test_arbitrage_agent_applies_confidence_adjustment() -> None:
    agent = ArbitrageAgent(
        interval=1.0,
        config=AgentRuntimeConfig(gemini_filter=True, signal_ttl_seconds=900),
        gemini_client=_FakeGemini(),
        raw_signal_provider=lambda: {
            "market_id": "a1",
            "direction": "NO",
            "confidence": 0.6,
            "size": 20.0,
            "spread_pct": 3.2,
        },
    )
    signal = await agent.evaluate()
    assert signal is not None
    assert signal.confidence == pytest.approx(0.75)
    assert signal.metadata["urgency"] == "high"
