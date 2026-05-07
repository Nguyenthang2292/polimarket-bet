from src.events.schemas import EnrichedSignalEvent
from src.live_trading.core.runtime import LiveTradingRuntime


def test_dedup_signals_prefers_higher_confidence():
    low = EnrichedSignalEvent(
        market_id="mkt-1",
        enrichment_status="success",
        confidence_score=0.25,
        predicted_yes_probability=0.40,
        enrichment_source="grok",
    )
    high = EnrichedSignalEvent(
        market_id="mkt-1",
        enrichment_status="success",
        confidence_score=0.85,
        predicted_yes_probability=0.52,
        enrichment_source="sentiment",
    )

    chosen = LiveTradingRuntime._dedup_signals([low, high])

    assert chosen.enrichment_source == "sentiment"
    assert chosen.confidence_score == 0.85
    assert chosen.predicted_yes_probability == 0.52
