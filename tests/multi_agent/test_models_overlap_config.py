from __future__ import annotations

from src.multi_agent.models import MultiAgentConfig


def test_multi_agent_config_parses_overlap_config() -> None:
    config = MultiAgentConfig.from_mapping(
        {
            "overlap": {
                "enabled": True,
                "focus_refresh_seconds": 12,
                "focus_size": 5,
                "per_agent_focus_quota": 2,
                "provider_timeout_seconds": 9,
                "min_candidate_sources": 2,
                "min_coverage_agents": 2,
                "coverage_window_seconds": 90,
                "require_overlap_for_consensus": True,
                "fallback_allow_uncoordinated": False,
                "source_weights": {"sniper": 1.2},
                "domain_pools": {
                    "crypto": {
                        "keywords": ["btc", "eth"],
                        "agent_allowlist": ["news_reader", "sniper"],
                    }
                },
            }
        }
    )

    assert config.overlap.enabled is True
    assert config.overlap.focus_refresh_seconds == 12
    assert config.overlap.provider_timeout_seconds == 9
    assert config.overlap.min_candidate_sources == 2
    assert config.overlap.require_overlap_for_consensus is True
    assert config.overlap.source_weights["sniper"] == 1.2
    assert config.overlap.domain_pools["crypto"].keywords == ["btc", "eth"]


def test_multi_agent_config_defaults_to_full_overlap_gating() -> None:
    config = MultiAgentConfig.from_mapping({})

    assert config.overlap.enabled is True
    assert config.overlap.focus_size == 0
    assert config.overlap.per_agent_focus_quota == 0
    assert config.overlap.provider_timeout_seconds == 15.0
    assert config.overlap.min_coverage_agents == 0
    assert config.overlap.require_overlap_for_consensus is True
    assert config.overlap.fallback_allow_uncoordinated is False
