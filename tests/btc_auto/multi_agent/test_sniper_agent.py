from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.agents.sniper_agent import SniperAgent
from src.btc_auto.multi_agent.models import AgentRuntimeConfig, SignalDirection


class _FakeGemini:
    def __init__(self, response: str) -> None:
        self._response = response

    async def chat(self, *_args, **_kwargs) -> str:
        return self._response


def _raw_signal() -> dict[str, object]:
    return {
        "market_id": "s1",
        "direction": "YES",
        "confidence": 0.63,
        "size": 15.0,
        "yes_price": 0.51,
        "indicators": {"rsi": 35, "ema_cross": 1, "macd": 0.3, "volume_spike": 1.8},
    }


@pytest.mark.asyncio
async def test_sniper_agent_filter_off_returns_raw_signal() -> None:
    agent = SniperAgent(
        interval=1.0,
        config=AgentRuntimeConfig(gemini_filter=False, signal_ttl_seconds=300),
        gemini_client=None,
        raw_signal_provider=_raw_signal,
    )
    signal = await agent.evaluate()
    assert signal is not None
    assert signal.direction == SignalDirection.YES
    assert signal.confidence == pytest.approx(0.63)


@pytest.mark.asyncio
async def test_sniper_agent_filter_on_invalid_verdict_returns_none() -> None:
    agent = SniperAgent(
        interval=1.0,
        config=AgentRuntimeConfig(gemini_filter=True, signal_ttl_seconds=300),
        gemini_client=_FakeGemini('{"valid": false, "confidence_adjustment": -0.2, "reasoning":"noise"}'),
        raw_signal_provider=_raw_signal,
    )
    assert await agent.evaluate() is None
