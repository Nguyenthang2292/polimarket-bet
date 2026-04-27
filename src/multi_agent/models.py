from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class SignalDirection(str, Enum):
    YES = "YES"
    NO = "NO"


class AgentStatus(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"


@dataclass(slots=True)
class AgentSignal:
    market_id: str
    direction: SignalDirection
    confidence: float
    size: float
    timestamp: datetime
    ttl_seconds: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SignalEvent:
    agent_name: str
    signal: AgentSignal
    event_type: str = "agent_signal"


@dataclass(slots=True)
class ConsensusDecision:
    market_id: str
    direction: SignalDirection
    contributing_agents: list[str]
    avg_confidence: float
    ensemble_size: float
    timestamp: datetime


@dataclass(slots=True)
class CapitalStatus:
    agent_name: str
    budget_limit: float
    deployed: float
    available: float
    utilization_pct: float


@dataclass(slots=True)
class EnsembleConfig:
    min_consensus: int = 3
    size_multiplier: float = 2.0
    ensemble_budget: float = 600.0
    signal_window_strategy: str = "per_agent_ttl"
    rolling_decay_factor: float = 0.5
    execution_enabled: bool = False
    min_weighted_vote: float = 0.0
    min_avg_confidence: float = 0.0


@dataclass(slots=True)
class DomainPoolConfig:
    keywords: list[str] = field(default_factory=list)
    agent_allowlist: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SharedPoolConfig:
    enabled: bool = True
    fetch_limit: int = 2000
    min_liquidity: float = 200.0
    staleness_seconds: float = 25.0
    order: str = "endDate"
    timeout_seconds: float = 10.0


@dataclass(slots=True)
class OverlapConfig:
    enabled: bool = True
    focus_refresh_seconds: int = 30
    focus_size: int = 0
    dynamic_focus_enabled: bool = False
    focus_score_threshold: float = 0.55
    max_focus_size: int = 10
    min_focus_size: int = 1
    per_agent_focus_quota: int = 0
    provider_timeout_seconds: float = 15.0
    min_candidate_sources: int = 1
    min_coverage_agents: int = 0
    coverage_window_seconds: int = 180
    require_overlap_for_consensus: bool = True
    fallback_allow_uncoordinated: bool = False
    source_weights: dict[str, float] = field(default_factory=dict)
    domain_pools: dict[str, DomainPoolConfig] = field(default_factory=dict)
    shared_pool: SharedPoolConfig = field(default_factory=SharedPoolConfig)


@dataclass(slots=True)
class AgentRuntimeConfig:
    enabled: bool = True
    interval_seconds: float = 60.0
    budget_limit: float = 300.0
    signal_ttl_seconds: int = 300
    reuse: str = ""
    gemini_filter: bool = False
    enable_search: bool = False
    evaluate_cache_window_seconds: int = 600
    evaluate_pull_timeout_seconds: float = 3.0


@dataclass(slots=True)
class GeminiConfig:
    model: str = "gemini-3.1-pro-preview-customtools"
    fallback_models: list[str] = field(
        default_factory=lambda: [
            "gemini-3.1-pro-preview",
            "gemini-3-pro-preview",
            "gemini-2.5-pro",
            "gemini-2.5-flash",
        ]
    )
    api_keys_env: str = "GEMINI_API_KEYS"
    enable_search: bool = True
    search_cascade: list[str] = field(
        default_factory=lambda: ["function_calling", "grounding", "serp_api"]
    )


@dataclass(slots=True)
class DynamoDBConfig:
    table_name: str = "multi_agent_signals"
    region: str = "ap-southeast-1"
    signal_ttl_days: int = 30


_DEFAULT_AGENT_CONFIGS: dict[str, AgentRuntimeConfig] = {
    "news_reader": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=300.0,
        budget_limit=300.0,
        signal_ttl_seconds=1800,
        reuse="enrichment",
        enable_search=True,
    ),
    "arbitrage": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=120.0,
        budget_limit=300.0,
        signal_ttl_seconds=900,
        reuse="scoring",
        gemini_filter=True,
        enable_search=False,
    ),
    "sniper": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=30.0,
        budget_limit=300.0,
        signal_ttl_seconds=300,
        reuse="signal_engine",
        gemini_filter=True,
        enable_search=False,
    ),
    "reader": AgentRuntimeConfig(
        enabled=False,
        interval_seconds=600.0,
        budget_limit=300.0,
        signal_ttl_seconds=3600,
        reuse="iching_rag",
        enable_search=False,
    ),
    "whale_hunter": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=60.0,
        budget_limit=300.0,
        signal_ttl_seconds=600,
        reuse="execution_dune",
        enable_search=True,
    ),
    "copycat": AgentRuntimeConfig(
        enabled=True,
        interval_seconds=30.0,
        budget_limit=300.0,
        signal_ttl_seconds=300,
        reuse="wallet_copy",
        gemini_filter=True,
        enable_search=False,
    ),
}


def _as_mapping(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {str(k): v for k, v in value.items()}


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return default


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _as_list_of_str(value: Any, default: list[str]) -> list[str]:
    if isinstance(value, list):
        parsed = [str(item).strip() for item in value if str(item).strip()]
        if parsed:
            return parsed
    if isinstance(value, str):
        parsed = [item.strip() for item in value.split(",") if item.strip()]
        if parsed:
            return parsed
    return list(default)


def _as_float_mapping(value: Any) -> dict[str, float]:
    raw = _as_mapping(value)
    parsed: dict[str, float] = {}
    for key, item in raw.items():
        parsed[str(key).strip()] = _as_float(item, 0.0)
    return {name: weight for name, weight in parsed.items() if name}


def _as_domain_pools(value: Any) -> dict[str, DomainPoolConfig]:
    raw = _as_mapping(value)
    pools: dict[str, DomainPoolConfig] = {}
    for key, payload in raw.items():
        name = str(key).strip()
        if not name:
            continue
        item = _as_mapping(payload)
        pools[name] = DomainPoolConfig(
            keywords=_as_list_of_str(item.get("keywords"), []),
            agent_allowlist=_as_list_of_str(item.get("agent_allowlist"), []),
        )
    return pools


def _parse_shared_pool_config(raw: dict[str, Any]) -> SharedPoolConfig:
    return SharedPoolConfig(
        enabled=_as_bool(raw.get("enabled"), True),
        fetch_limit=max(1, _as_int(raw.get("fetch_limit"), 2000)),
        min_liquidity=max(0.0, _as_float(raw.get("min_liquidity"), 200.0)),
        staleness_seconds=max(1.0, _as_float(raw.get("staleness_seconds"), 25.0)),
        order=str(raw.get("order", "endDate")).strip() or "endDate",
        timeout_seconds=max(1.0, _as_float(raw.get("timeout_seconds"), 10.0)),
    )


def _parse_gemini_config(raw: dict[str, Any]) -> GeminiConfig:
    return GeminiConfig(
        model=str(raw.get("model", "gemini-3.1-pro-preview-customtools")).strip()
        or "gemini-3.1-pro-preview-customtools",
        fallback_models=_as_list_of_str(
            raw.get("fallback_models"),
            [
                "gemini-3.1-pro-preview",
                "gemini-3-pro-preview",
                "gemini-2.5-pro",
                "gemini-2.5-flash",
            ],
        ),
        api_keys_env=str(raw.get("api_keys_env", "GEMINI_API_KEYS")).strip() or "GEMINI_API_KEYS",
        enable_search=_as_bool(raw.get("enable_search"), True),
        search_cascade=_as_list_of_str(
            raw.get("search_cascade"),
            ["function_calling", "grounding", "serp_api"],
        ),
    )


def _parse_ensemble_config(raw: dict[str, Any]) -> EnsembleConfig:
    return EnsembleConfig(
        min_consensus=max(1, _as_int(raw.get("min_consensus"), 3)),
        size_multiplier=max(0.1, _as_float(raw.get("size_multiplier"), 2.0)),
        ensemble_budget=max(0.0, _as_float(raw.get("ensemble_budget"), 600.0)),
        signal_window_strategy=str(raw.get("signal_window_strategy", "per_agent_ttl")).strip()
        or "per_agent_ttl",
        rolling_decay_factor=max(0.0, _as_float(raw.get("rolling_decay_factor"), 0.5)),
        execution_enabled=_as_bool(raw.get("execution_enabled"), False),
        min_weighted_vote=max(0.0, _as_float(raw.get("min_weighted_vote"), 0.0)),
        min_avg_confidence=max(0.0, _as_float(raw.get("min_avg_confidence"), 0.0)),
    )


def _parse_overlap_config(raw: dict[str, Any]) -> OverlapConfig:
    return OverlapConfig(
        enabled=_as_bool(raw.get("enabled"), True),
        focus_refresh_seconds=max(1, _as_int(raw.get("focus_refresh_seconds"), 30)),
        focus_size=max(0, _as_int(raw.get("focus_size"), 0)),
        dynamic_focus_enabled=_as_bool(raw.get("dynamic_focus_enabled"), False),
        focus_score_threshold=max(0.0, _as_float(raw.get("focus_score_threshold"), 0.55)),
        max_focus_size=max(1, _as_int(raw.get("max_focus_size"), 10)),
        min_focus_size=max(1, _as_int(raw.get("min_focus_size"), 1)),
        per_agent_focus_quota=max(0, _as_int(raw.get("per_agent_focus_quota"), 0)),
        provider_timeout_seconds=max(1.0, _as_float(raw.get("provider_timeout_seconds"), 15.0)),
        min_candidate_sources=max(1, _as_int(raw.get("min_candidate_sources"), 1)),
        min_coverage_agents=max(0, _as_int(raw.get("min_coverage_agents"), 0)),
        coverage_window_seconds=max(1, _as_int(raw.get("coverage_window_seconds"), 180)),
        require_overlap_for_consensus=_as_bool(raw.get("require_overlap_for_consensus"), True),
        fallback_allow_uncoordinated=_as_bool(raw.get("fallback_allow_uncoordinated"), False),
        source_weights=_as_float_mapping(raw.get("source_weights")),
        domain_pools=_as_domain_pools(raw.get("domain_pools")),
        shared_pool=_parse_shared_pool_config(_as_mapping(raw.get("shared_pool"))),
    )


def _parse_agent_configs(raw: dict[str, Any]) -> dict[str, AgentRuntimeConfig]:
    agents: dict[str, AgentRuntimeConfig] = {}
    for name, defaults in _DEFAULT_AGENT_CONFIGS.items():
        item = _as_mapping(raw.get(name))
        agents[name] = AgentRuntimeConfig(
            enabled=_as_bool(item.get("enabled"), defaults.enabled),
            interval_seconds=max(0.01, _as_float(item.get("interval_seconds"), defaults.interval_seconds)),
            budget_limit=max(0.0, _as_float(item.get("budget_limit"), defaults.budget_limit)),
            signal_ttl_seconds=max(1, _as_int(item.get("signal_ttl_seconds"), defaults.signal_ttl_seconds)),
            reuse=str(item.get("reuse", defaults.reuse)).strip() or defaults.reuse,
            gemini_filter=_as_bool(item.get("gemini_filter"), defaults.gemini_filter),
            enable_search=_as_bool(item.get("enable_search"), defaults.enable_search),
            evaluate_cache_window_seconds=max(
                1,
                _as_int(
                    item.get("evaluate_cache_window_seconds"),
                    defaults.evaluate_cache_window_seconds,
                ),
            ),
            evaluate_pull_timeout_seconds=max(
                0.1,
                _as_float(
                    item.get("evaluate_pull_timeout_seconds"),
                    defaults.evaluate_pull_timeout_seconds,
                ),
            ),
        )
    return agents


def _parse_dynamodb_config(raw: dict[str, Any]) -> DynamoDBConfig:
    return DynamoDBConfig(
        table_name=str(raw.get("table_name", "multi_agent_signals")).strip() or "multi_agent_signals",
        region=str(raw.get("region", "ap-southeast-1")).strip() or "ap-southeast-1",
        signal_ttl_days=max(1, _as_int(raw.get("signal_ttl_days"), 30)),
    )


@dataclass(slots=True)
class MultiAgentConfig:
    total_capital: float = 0.0
    gemini: GeminiConfig = field(default_factory=GeminiConfig)
    ensemble: EnsembleConfig = field(default_factory=EnsembleConfig)
    overlap: OverlapConfig = field(default_factory=OverlapConfig)
    agents: dict[str, AgentRuntimeConfig] = field(
        default_factory=lambda: {
            name: AgentRuntimeConfig(
                enabled=cfg.enabled,
                interval_seconds=cfg.interval_seconds,
                budget_limit=cfg.budget_limit,
                signal_ttl_seconds=cfg.signal_ttl_seconds,
                reuse=cfg.reuse,
                gemini_filter=cfg.gemini_filter,
                enable_search=cfg.enable_search,
                evaluate_cache_window_seconds=cfg.evaluate_cache_window_seconds,
                evaluate_pull_timeout_seconds=cfg.evaluate_pull_timeout_seconds,
            )
            for name, cfg in _DEFAULT_AGENT_CONFIGS.items()
        }
    )
    dynamodb: DynamoDBConfig = field(default_factory=DynamoDBConfig)

    @classmethod
    def from_mapping(cls, raw: dict[str, Any] | None) -> "MultiAgentConfig":
        payload = raw or {}
        return cls(
            total_capital=max(0.0, _as_float(payload.get("total_capital"), 0.0)),
            gemini=_parse_gemini_config(_as_mapping(payload.get("gemini"))),
            ensemble=_parse_ensemble_config(_as_mapping(payload.get("ensemble"))),
            overlap=_parse_overlap_config(_as_mapping(payload.get("overlap"))),
            agents=_parse_agent_configs(_as_mapping(payload.get("agents"))),
            dynamodb=_parse_dynamodb_config(_as_mapping(payload.get("dynamodb"))),
        )

