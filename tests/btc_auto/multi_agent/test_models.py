from __future__ import annotations

from datetime import datetime, timezone

from src.btc_auto.multi_agent.models import (
    AgentSignal,
    AgentStatus,
    MultiAgentConfig,
    SignalDirection,
)


def test_signal_direction_values_match_design() -> None:
    assert SignalDirection.YES.value == "YES"
    assert SignalDirection.NO.value == "NO"
    assert AgentStatus.HEALTHY.value == "HEALTHY"
    assert AgentStatus.DEGRADED.value == "DEGRADED"
    assert AgentStatus.FAILED.value == "FAILED"


def test_agentsignal_metadata_default_is_not_shared() -> None:
    first = AgentSignal(
        market_id="m1",
        direction=SignalDirection.YES,
        confidence=0.8,
        size=10.0,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=60,
    )
    second = AgentSignal(
        market_id="m1",
        direction=SignalDirection.NO,
        confidence=0.2,
        size=9.0,
        timestamp=datetime.now(timezone.utc),
        ttl_seconds=60,
    )
    first.metadata["key"] = "value"
    assert second.metadata == {}


def test_models_are_serialization_friendly() -> None:
    signal = AgentSignal(
        market_id="m-serialize",
        direction=SignalDirection.YES,
        confidence=0.77,
        size=42.5,
        timestamp=datetime(2026, 4, 20, 10, 30, 0),
        ttl_seconds=120,
        metadata={"source": "unit"},
    )
    payload = {
        "market_id": signal.market_id,
        "direction": signal.direction.value,
        "timestamp": signal.timestamp.isoformat(),
        "confidence": signal.confidence,
        "size": signal.size,
    }
    assert payload["direction"] == "YES"
    assert payload["timestamp"] == "2026-04-20T10:30:00"


def test_multi_agent_config_from_mapping_has_defaults_for_optional_fields() -> None:
    cfg = MultiAgentConfig.from_mapping(
        {
            "agents": {
                "news_reader": {"enabled": True},
            }
        }
    )
    assert cfg.gemini.model == "gemini-3.1-pro-preview-customtools"
    assert cfg.gemini.fallback_models == [
        "gemini-3.1-pro-preview",
        "gemini-3-pro-preview",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
    ]
    assert cfg.gemini.api_keys_env == "GEMINI_API_KEYS"
    assert cfg.ensemble.min_consensus == 3
    assert cfg.ensemble.execution_enabled is False
    assert cfg.dynamodb.table_name == "multi_agent_signals"
    assert cfg.agents["news_reader"].interval_seconds == 300.0
    assert cfg.agents["news_reader"].signal_ttl_seconds == 1800
    assert cfg.agents["news_reader"].enable_search is True


def test_multi_agent_config_maps_new_schema_fields() -> None:
    cfg = MultiAgentConfig.from_mapping(
        {
            "gemini": {
                "model": "gemini-custom",
                "fallback_models": ["gemini-a", "gemini-b"],
                "api_keys_env": "CUSTOM_KEYS",
                "enable_search": False,
                "search_cascade": ["grounding", "serp_api"],
            },
            "agents": {
                "sniper": {"gemini_filter": True, "enable_search": False},
            },
        }
    )
    assert cfg.gemini.model == "gemini-custom"
    assert cfg.gemini.fallback_models == ["gemini-a", "gemini-b"]
    assert cfg.gemini.api_keys_env == "CUSTOM_KEYS"
    assert cfg.gemini.enable_search is False
    assert cfg.gemini.search_cascade == ["grounding", "serp_api"]
    assert cfg.agents["sniper"].gemini_filter is True
    assert cfg.agents["sniper"].enable_search is False


def test_multi_agent_config_parses_ensemble_execution_enabled_flag() -> None:
    cfg = MultiAgentConfig.from_mapping(
        {
            "ensemble": {
                "execution_enabled": "true",
            }
        }
    )
    assert cfg.ensemble.execution_enabled is True

