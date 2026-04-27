from __future__ import annotations

from src.multi_agent.models import MultiAgentConfig


def test_multi_agent_config_parses_overlap_config() -> None:
    config = MultiAgentConfig.from_mapping(
        {
            "overlap": {
                "enabled": True,
                "focus_refresh_seconds": 12,
                "focus_size": 5,
                "dynamic_focus_enabled": True,
                "focus_score_threshold": 0.61,
                "max_focus_size": 9,
                "min_focus_size": 2,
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
                "shared_pool": {
                    "enabled": True,
                    "fetch_limit": 1500,
                    "min_liquidity": 111.0,
                    "staleness_seconds": 20.0,
                    "order": "volume",
                    "timeout_seconds": 7.0,
                },
            }
        }
    )

    assert config.overlap.enabled is True
    assert config.overlap.focus_refresh_seconds == 12
    assert config.overlap.dynamic_focus_enabled is True
    assert config.overlap.focus_score_threshold == 0.61
    assert config.overlap.max_focus_size == 9
    assert config.overlap.min_focus_size == 2
    assert config.overlap.provider_timeout_seconds == 9
    assert config.overlap.min_candidate_sources == 2
    assert config.overlap.require_overlap_for_consensus is True
    assert config.overlap.source_weights["sniper"] == 1.2
    assert config.overlap.domain_pools["crypto"].keywords == ["btc", "eth"]
    assert config.overlap.shared_pool.fetch_limit == 1500
    assert config.overlap.shared_pool.order == "volume"
    assert config.overlap.shared_pool.timeout_seconds == 7.0


def test_multi_agent_config_defaults_to_full_overlap_gating() -> None:
    config = MultiAgentConfig.from_mapping({})

    assert config.overlap.enabled is True
    assert config.overlap.focus_size == 0
    assert config.overlap.dynamic_focus_enabled is False
    assert config.overlap.focus_score_threshold == 0.55
    assert config.overlap.max_focus_size == 10
    assert config.overlap.min_focus_size == 1
    assert config.overlap.per_agent_focus_quota == 0
    assert config.overlap.provider_timeout_seconds == 15.0
    assert config.overlap.min_coverage_agents == 0
    assert config.overlap.require_overlap_for_consensus is True
    assert config.overlap.fallback_allow_uncoordinated is False
    assert config.overlap.shared_pool.enabled is True


def test_multi_agent_config_parses_agent_evaluate_runtime_fields() -> None:
    config = MultiAgentConfig.from_mapping(
        {
            "agents": {
                "copycat": {
                    "evaluate_cache_window_seconds": 240,
                    "evaluate_pull_timeout_seconds": 1.75,
                },
                "whale_hunter": {
                    "evaluate_cache_window_seconds": 0,
                    "evaluate_pull_timeout_seconds": 0.0,
                },
            }
        }
    )

    assert config.agents["copycat"].evaluate_cache_window_seconds == 240
    assert config.agents["copycat"].evaluate_pull_timeout_seconds == 1.75
    # clamped by parser guards
    assert config.agents["whale_hunter"].evaluate_cache_window_seconds == 1
    assert config.agents["whale_hunter"].evaluate_pull_timeout_seconds == 0.1
