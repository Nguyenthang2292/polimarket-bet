from __future__ import annotations

import pytest

from src.btc_auto.multi_agent.agents.reader_agent import ReaderAgent
from src.btc_auto.multi_agent.models import AgentRuntimeConfig, SignalDirection


class _FakeGemini:
    async def chat(self, *_args, **_kwargs) -> str:
        return (
            '{"direction":"NO","confidence":0.74,"size_usd":30,'
            '"key_evidence":"official filing states delay","reasoning":"direct filing language"}'
        )


@pytest.mark.asyncio
async def test_reader_agent_maps_evidence_payload_into_metadata() -> None:
    agent = ReaderAgent(
        interval=1.0,
        config=AgentRuntimeConfig(signal_ttl_seconds=3600, enable_search=False),
        gemini_client=_FakeGemini(),
        context_provider=lambda: [
            {
                "market_id": "doc-1",
                "question": "Will approval happen before deadline?",
                "evidence": ["SEC filing says timeline moved", "Court order extends review window"],
            }
        ],
    )
    signal = await agent.evaluate()
    assert signal is not None
    assert signal.market_id == "doc-1"
    assert signal.direction == SignalDirection.NO
    assert signal.metadata["key_evidence"] == "official filing states delay"
    assert signal.metadata["evidence_payload"] == [
        "SEC filing says timeline moved",
        "Court order extends review window",
    ]
