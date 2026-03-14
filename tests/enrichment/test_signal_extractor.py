from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.enrichment.exceptions import ExtractionFailedError
from src.enrichment.signal_extractor import SignalExtractor


@pytest.mark.asyncio
async def test_extract_returns_grok_signal_when_valid() -> None:
    grok_client = MagicMock()
    grok_client.chat_complete = AsyncMock(
        return_value='{"agreement_ratio": 0.71, "confidence_score": 0.66, "source_quality": 0.55}',
    )
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        return_value='{"agreement_ratio": 0.11, "confidence_score": 0.22, "source_quality": 0.33}',
    )

    extractor = SignalExtractor(grok_client=grok_client, gemini_client=gemini_client)
    signal = await extractor.extract(raw_analysis="raw", model="grok-4")

    assert signal.agreement_ratio == pytest.approx(0.71)
    assert signal.confidence_score == pytest.approx(0.66)
    assert signal.source_quality == pytest.approx(0.55)
    gemini_client.complete.assert_not_called()


@pytest.mark.asyncio
async def test_extract_falls_back_to_gemini_when_grok_invalid() -> None:
    grok_client = MagicMock()
    grok_client.chat_complete = AsyncMock(
        return_value='{"agreement_ratio": 1.4, "confidence_score": 0.5, "source_quality": 0.6}',
    )
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(
        return_value='{"agreement_ratio": 0.24, "confidence_score": 0.51, "source_quality": 0.72}',
    )

    extractor = SignalExtractor(grok_client=grok_client, gemini_client=gemini_client)
    signal = await extractor.extract(raw_analysis="raw", model="grok-4")

    assert signal.agreement_ratio == pytest.approx(0.24)
    assert signal.confidence_score == pytest.approx(0.51)
    assert signal.source_quality == pytest.approx(0.72)
    gemini_client.complete.assert_called_once()


@pytest.mark.asyncio
async def test_extract_raises_when_both_extractors_fail() -> None:
    grok_client = MagicMock()
    grok_client.chat_complete = AsyncMock(return_value="not-json")
    gemini_client = MagicMock()
    gemini_client.complete = AsyncMock(side_effect=RuntimeError("gemini failed"))

    extractor = SignalExtractor(grok_client=grok_client, gemini_client=gemini_client)
    with pytest.raises(ExtractionFailedError):
        await extractor.extract(raw_analysis="raw", model="grok-4")


def test_parse_signal_payload_handles_markdown_code_fence() -> None:
    extractor = SignalExtractor(grok_client=MagicMock(), gemini_client=None)
    payload = """```json
{
  "agreement_ratio": 0.3,
  "confidence_score": 0.4,
  "source_quality": 0.5
}
```"""

    parsed = extractor._parse_signal_payload(payload)

    assert parsed == {
        "agreement_ratio": 0.3,
        "confidence_score": 0.4,
        "source_quality": 0.5,
    }
