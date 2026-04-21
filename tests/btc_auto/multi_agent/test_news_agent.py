from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.agents.news_agent import NewsAgent
from src.btc_auto.multi_agent.models import AgentRuntimeConfig, SignalDirection


class _FakeGemini:
    def __init__(self, response: str) -> None:
        self._response = response

    async def chat(self, *_args, **_kwargs) -> str:
        return self._response


@pytest.mark.asyncio
async def test_news_agent_parse_valid_json_returns_signal() -> None:
    agent = NewsAgent(
        interval=1.0,
        config=AgentRuntimeConfig(signal_ttl_seconds=120, enable_search=True),
        gemini_client=_FakeGemini(
            '{"direction":"YES","confidence":0.82,"size_usd":25,"reasoning":"fresh catalyst"}'
        ),
        market_provider=lambda: [
            {"id": "m1", "question": "Will X happen?", "yes_price": 0.51, "end_date": "2026-12-31"}
        ],
    )
    signal = await agent.evaluate()
    assert signal is not None
    assert signal.market_id == "m1"
    assert signal.direction == SignalDirection.YES
    assert signal.confidence == pytest.approx(0.82)
    assert signal.size == pytest.approx(25.0)
    assert signal.ttl_seconds == 120


@pytest.mark.asyncio
async def test_news_agent_skip_response_returns_none() -> None:
    agent = NewsAgent(
        interval=1.0,
        config=AgentRuntimeConfig(signal_ttl_seconds=120, enable_search=True),
        gemini_client=_FakeGemini(
            '{"direction":"SKIP","confidence":0.2,"size_usd":0,"reasoning":"no edge"}'
        ),
        market_provider=lambda: [
            {"id": "m1", "question": "Will X happen?", "yes_price": 0.51, "end_date": "2026-12-31"}
        ],
    )
    assert await agent.evaluate() is None
