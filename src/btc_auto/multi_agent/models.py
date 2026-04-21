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


@dataclass(slots=True)
class AgentRuntimeConfig:
    enabled: bool = True
    interval_seconds: float = 60.0
    budget_limit: float = 300.0
    signal_ttl_seconds: int = 300
    reuse: str = ""
    gemini_filter: bool = False
    enable_search: bool = False


@dataclass(slots=True)
class GeminiConfig:
    model: str = "gemini-pro-3.1"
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


@dataclass(slots=True)
class MultiAgentConfig:
    gemini: GeminiConfig = field(default_factory=GeminiConfig)
    ensemble: EnsembleConfig = field(default_factory=EnsembleConfig)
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
            )
            for name, cfg in _DEFAULT_AGENT_CONFIGS.items()
        }
    )
    dynamodb: DynamoDBConfig = field(default_factory=DynamoDBConfig)

    @classmethod
    def from_mapping(cls, raw: dict[str, Any] | None) -> "MultiAgentConfig":
        payload = raw or {}
        gemini_raw = _as_mapping(payload.get("gemini"))
        ensemble_raw = _as_mapping(payload.get("ensemble"))
        agents_raw = _as_mapping(payload.get("agents"))
        dynamodb_raw = _as_mapping(payload.get("dynamodb"))

        gemini = GeminiConfig(
            model=str(gemini_raw.get("model", "gemini-pro-3.1")).strip() or "gemini-pro-3.1",
            api_keys_env=str(gemini_raw.get("api_keys_env", "GEMINI_API_KEYS")).strip()
            or "GEMINI_API_KEYS",
            enable_search=_as_bool(gemini_raw.get("enable_search"), True),
            search_cascade=_as_list_of_str(
                gemini_raw.get("search_cascade"),
                ["function_calling", "grounding", "serp_api"],
            ),
        )

        ensemble = EnsembleConfig(
            min_consensus=max(1, _as_int(ensemble_raw.get("min_consensus"), 3)),
            size_multiplier=max(0.1, _as_float(ensemble_raw.get("size_multiplier"), 2.0)),
            ensemble_budget=max(0.0, _as_float(ensemble_raw.get("ensemble_budget"), 600.0)),
            signal_window_strategy=str(
                ensemble_raw.get("signal_window_strategy", "per_agent_ttl")
            ).strip()
            or "per_agent_ttl",
            rolling_decay_factor=max(
                0.0, _as_float(ensemble_raw.get("rolling_decay_factor"), 0.5)
            ),
        )

        agents: dict[str, AgentRuntimeConfig] = {}
        for name, defaults in _DEFAULT_AGENT_CONFIGS.items():
            item = _as_mapping(agents_raw.get(name))
            agents[name] = AgentRuntimeConfig(
                enabled=_as_bool(item.get("enabled"), defaults.enabled),
                interval_seconds=max(
                    0.01, _as_float(item.get("interval_seconds"), defaults.interval_seconds)
                ),
                budget_limit=max(
                    0.0, _as_float(item.get("budget_limit"), defaults.budget_limit)
                ),
                signal_ttl_seconds=max(
                    1, _as_int(item.get("signal_ttl_seconds"), defaults.signal_ttl_seconds)
                ),
                reuse=str(item.get("reuse", defaults.reuse)).strip() or defaults.reuse,
                gemini_filter=_as_bool(item.get("gemini_filter"), defaults.gemini_filter),
                enable_search=_as_bool(item.get("enable_search"), defaults.enable_search),
            )

        dynamodb = DynamoDBConfig(
            table_name=str(dynamodb_raw.get("table_name", "multi_agent_signals")).strip()
            or "multi_agent_signals",
            region=str(dynamodb_raw.get("region", "ap-southeast-1")).strip() or "ap-southeast-1",
            signal_ttl_days=max(1, _as_int(dynamodb_raw.get("signal_ttl_days"), 30)),
        )

        return cls(gemini=gemini, ensemble=ensemble, agents=agents, dynamodb=dynamodb)

