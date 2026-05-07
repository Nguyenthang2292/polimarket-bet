from src.events.schemas import EnrichedSignalEvent
from src.enrichment.provider_circuit import ProviderCircuitBreaker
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


def test_provider_circuit_snapshot_includes_sentiment_providers():
    runtime = object.__new__(LiveTradingRuntime)
    breaker = ProviderCircuitBreaker(operator_ttl_sec=60.0, transient_ttl_sec=60.0)
    breaker.open("reddit", kind="transient", reason="api_rate_limit", detail=None)
    runtime._provider_circuit = breaker

    snapshot = runtime._provider_circuit_snapshot()

    assert set(snapshot) == {"grok", "gemini", "twitter", "reddit", "comprehend"}
    assert snapshot["reddit"]["open"] is True
    assert snapshot["twitter"]["open"] is False
    assert snapshot["comprehend"]["open"] is False
