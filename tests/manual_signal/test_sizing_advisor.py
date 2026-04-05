from __future__ import annotations

import asyncio

from src.manual_signal.models import SourceResult, WinnerPrediction
from src.manual_signal.sizing_advisor import GeminiSizingAdvisor


class _StubGeminiClient:
    def __init__(self, response: str) -> None:
        self._response = response

    async def complete(self, prompt: str) -> str:
        assert "BASE_STAKE:" in prompt
        return self._response


def _prediction() -> WinnerPrediction:
    return WinnerPrediction(
        recommended_team="Team Home",
        weighted_score=0.8,
        sources=[SourceResult("grok", 0.6, "Team Home", "reason", 0.8)],
        sources_agreement="majority",
    )


def test_sizing_advisor_falls_back_when_client_is_missing() -> None:
    advisor = GeminiSizingAdvisor(None)
    advice = asyncio.run(
        advisor.advise(
            balance_usdc=1000.0,
            winner_prediction=_prediction(),
            iching_verdict="NO",
            iching_interpretation="N/A",
            martingale_step=2,
            consecutive_losses=3,
        )
    )

    assert advice.base_stake == 10.0
    assert advice.martingale_strategy == "CLASSIC"
    assert advice.risk_warning is not None


def test_sizing_advisor_parses_structured_response() -> None:
    client = _StubGeminiClient(
        "\n".join(
            [
                "BASE_STAKE: 25.5",
                "MARTINGALE_STRATEGY: dalembert",
                "MARTINGALE_STAKE: 40.0",
                "STRATEGY_RATIONALE: Keep escalation moderate.",
                "RISK_WARNING: NONE",
            ]
        )
    )
    advisor = GeminiSizingAdvisor(client)
    advice = asyncio.run(
        advisor.advise(
            balance_usdc=500.0,
            winner_prediction=_prediction(),
            iching_verdict="YES",
            iching_interpretation="Good signal",
            martingale_step=1,
            consecutive_losses=1,
        )
    )

    assert advice.base_stake == 25.5
    assert advice.martingale_strategy == "DALEMBERT"
    assert advice.martingale_stake == 40.0
    assert advice.risk_warning is None
