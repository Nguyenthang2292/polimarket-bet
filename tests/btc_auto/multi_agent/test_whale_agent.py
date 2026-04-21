from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.agents.whale_agent import WhaleAgent
from src.btc_auto.multi_agent.models import AgentRuntimeConfig


class _FakeGemini:
    async def chat(self, *_args, **_kwargs) -> str:
        return (
            '{"direction":"YES","confidence":0.8,"size_usd":40,'
            '"whale_count":6,"reasoning":"clustered buys from top wallets"}'
        )


@pytest.mark.asyncio
async def test_whale_agent_maps_whale_count_metadata() -> None:
    agent = WhaleAgent(
        interval=1.0,
        config=AgentRuntimeConfig(signal_ttl_seconds=600, enable_search=True),
        gemini_client=_FakeGemini(),
        whale_data_provider=lambda: [
            {
                "market_id": "w1",
                "question": "Will event happen?",
                "whale_count": 3,
                "yes_price": 0.49,
            }
        ],
    )
    signal = await agent.evaluate()
    assert signal is not None
    assert signal.metadata["whale_count"] == 6
